import copy
import csv
import functools
import json
import math
import zoneinfo
from itertools import groupby

from django.conf import settings
from django.contrib.auth import login
from django.core.cache import cache
from django.http import (
    Http404, HttpResponse, HttpResponseNotAllowed, HttpResponseRedirect,
    JsonResponse,
)
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.generic import (
    DetailView, ListView, RedirectView, TemplateView, View,
)

from braces.views import CsrfExemptMixin, MessageMixin
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)
from reportlab.rl_config import defaultPageSize

from api import serializers
from entries.models import (
    CompetitionEntry, EntryUser, ResultsMode, Session, SessionEntry,
    SessionRound, TargetAllocation,
)
from entries.views import CompetitionMixin, TargetListApi, TargetListBase
from olympic.models import OlympicSessionRound

from .forms import get_arrow_formset, get_dozen_formset
from .mixins import ResultModeMixin
from .models import Arrow, Dozen, Score


class InputScores(TargetListBase):
    template_name = 'scores/input_scores.html'
    admin_required = True

    def get_queryset(self):
        return super(InputScores, self).get_queryset().order_by('session_entry__session_round__session', 'boss', 'target').select_related('score')

    def add_unallocated_entries(self, target_list):
        pass

    def get_context_data(self, **kwargs):
        context = super(InputScores, self).get_context_data(**kwargs)

        modified = False
        for allocation in self.allocations.filter(score__isnull=True):
            Score.objects.create(target=allocation)
            modified = True
        if modified:
            context['target_list'] = self.get_target_list()

        allocations = self.allocations.select_related('score')

        for session in context['target_list']:
            if cache.get('bosses_cache_%d' % session.pk):
                allocations = allocations.exclude(session_entry__session_round__session=session)

        entered_per_end = None
        if allocations:
            entered_per_end = allocations[0].session_entry.session_round.session.arrows_entered_per_end

        arrows = Arrow.objects.filter(score__target__in=allocations).values('arrow_of_round', 'score__target_id')
        dozens = Dozen.objects.filter(score__target__in=allocations).values('score__target_id', 'dozen')
        target_lookup = {}
        for arrow in arrows:
            target = arrow['score__target_id']
            if target not in target_lookup:
                target_lookup[target] = {}
            dozen = math.floor((arrow['arrow_of_round'] - 1) / entered_per_end)
            dozen = int(dozen) + 1
            if dozen not in target_lookup[target]:
                target_lookup[target][dozen] = []
            target_lookup[target][dozen].append(arrow)

        for dozen in dozens:
            target = dozen['score__target_id']
            if target not in target_lookup:
                target_lookup[target] = {}
            if dozen['dozen'] not in target_lookup[target]:
                target_lookup[target][dozen['dozen']] = range(entered_per_end)

        for session, options in context['target_list'].items():
            session_round = options['rounds'][0]
            cache_key = 'bosses_cache_%d' % session.pk
            targets = options['targets']
            bosses = options['bosses'] = cache.get(cache_key) or []
            dozens = options['dozens'] = range(1, 1 + int(session_round.shot_round.arrows / session_round.session.arrows_entered_per_end))
            if bosses:
                continue
            for boss, allocations in groupby(targets, lambda t: t.boss):
                combined_lookup = {}
                allocations = list(allocations)
                for dozen in dozens:
                    combined_lookup[dozen] = True
                    for allocation in allocations:
                        if allocation.session_entry.present and not allocation.score.retired and (
                            allocation.id not in target_lookup or
                            dozen not in target_lookup[allocation.id] or
                            not len(target_lookup[allocation.id][dozen]) == session_round.session.arrows_entered_per_end
                        ):
                            combined_lookup[dozen] = False
                bosses.append((boss, combined_lookup))
            session_complete = bosses and functools.reduce(
                lambda x, y: x and y,
                [functools.reduce(lambda x, y: x and y, b[1].values()) for b in bosses],
            )
            if session_complete:
                cache.set(cache_key, bosses, 30000)

        if 'ft' in self.request.GET and 'fd' in self.request.GET and 'fs' in self.request.GET:
            context['focus'] = self.request.GET['fd'] + '-' + self.request.GET['ft'] + '-' + self.request.GET['fs']

        return context


class InputArrowsView(CompetitionMixin, TemplateView):
    template_name = 'input_arrows.html'
    next_url_name = 'input_scores'

    def get_next_exists(self, session_id, boss):
        return Score.objects.filter(target__session_entry__session_round__session=session_id, target__boss=int(boss) + 1).order_by('target__target').exists()

    def get_context_data(self, **kwargs):
        context = super(InputArrowsView, self).get_context_data(**kwargs)
        session_id = self.kwargs['session_id']
        session = Session.objects.get(pk=session_id)
        boss = self.kwargs['boss']
        dozen = self.kwargs['dozen']
        scores = Score.objects.filter(target__session_entry__session_round__session=session_id, target__boss=boss, target__session_entry__present=True).order_by('target__target').select_related()
        try:
            forms = get_arrow_formset(scores, session_id, boss, dozen, scores[0].target.session_entry.session_round.session.arrows_entered_per_end)
            round = scores[0].target.session_entry.session_round
        except IndexError:
            forms = None
            round = None
        context.update({
            'session': session,
            'scores': scores,
            'forms': forms,
            'round': round,
            'dozen': dozen,
            'boss': boss,
            'next_exists': self.get_next_exists(session_id, boss),
        })
        return context

    def post(self, request, slug, session_id, boss, dozen):
        scores = Score.objects.filter(target__session_entry__session_round__session=session_id, target__boss=boss).order_by('target__target').select_related()
        forms = get_arrow_formset(scores, session_id, boss, dozen, scores[0].target.session_entry.session_round.session.arrows_entered_per_end, data=request.POST)
        arrows = []
        failed = False
        for score in forms:
            score['retiring_form'].save()
            for form in score['forms']:
                if form.is_valid():
                    arrows.append(form.save(commit=False))
                else:
                    failed = True
        if not failed:
            for arrow in arrows:
                arrow.save()
            for score in scores:
                score.update_score()
                score.save(force_update=True)
            if self.request.POST.get('next'):
                success_url = reverse('input_arrows', kwargs={'slug': slug, 'session_id': session_id, 'boss': int(boss) + 1, 'dozen': dozen})
            else:
                success_url = reverse(self.next_url_name, kwargs={'slug': slug}) + '?fd={0}&ft={1}&fs={2}'.format(dozen, boss, session_id)
            return HttpResponseRedirect(success_url)
        next_exists = self.get_next_exists(session_id, boss)
        return render(request, self.template, locals())


class InputDozens(CompetitionMixin, TemplateView):
    template_name = 'input_dozens.html'
    next_url_name = 'input_scores'

    def get_next_exists(self, session_id, boss):
        return Score.objects.filter(target__session_entry__session_round__session=session_id, target__boss=int(boss) + 1).order_by('target__target').exists()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        scores = Score.objects.filter(
            target__session_entry__session_round__session=self.kwargs['session_id'],
            target__boss=self.kwargs['boss'],
            target__session_entry__present=True,
            retired=False,
        ).order_by('target__target').select_related()
        next_exists = self.get_next_exists(self.kwargs['session_id'], self.kwargs['boss'])
        num_dozens = int(SessionRound.objects.filter(session__pk=self.kwargs['session_id'])[0].shot_round.arrows / 12)
        try:
            context['forms'] = get_dozen_formset(scores, num_dozens, self.kwargs['dozen'])
        except IndexError:
            pass
        context.update({
            'next_exists': next_exists,
        })
        return context

    def post(self, request, slug, session_id, boss, dozen):
        competition = self.competition
        scores = Score.objects.filter(
            target__session_entry__session_round__session=session_id,
            target__boss=boss,
            target__session_entry__present=True,
            retired=False,
        ).order_by('target__target').select_related()
        num_dozens = SessionRound.objects.filter(session__pk=session_id)[0].shot_round.arrows / 12
        try:
            forms = get_dozen_formset(scores, num_dozens, dozen, data=request.POST)
        except IndexError:
            forms = []
        dozens = []
        failed = False
        for score in forms:
            if score['form'].is_valid():
                dozens.append(score['form'].save(commit=False))
                if score['score_form']:
                    if score['score_form'].is_valid():
                        score['score_form'].save(commit=False)
                    else:
                        failed = True
            else:
                failed = True
        if not failed:
            for dbdozen in dozens:
                dbdozen.save()
            for score in scores:
                score.update_score()
                score.save(force_update=True)
            if self.request.POST.get('next'):
                success_url = reverse('input_dozens', kwargs={'slug': slug, 'session_id': session_id, 'boss': int(boss) + 1, 'dozen': dozen})
            else:
                success_url = reverse(self.next_url_name, kwargs={'slug': slug}) + '?fd={0}&ft={1}&fs={2}'.format(dozen, boss, session_id)
            return HttpResponseRedirect(success_url)
        next_exists = self.get_next_exists(session_id, boss)
        return render(request, self.template, locals())


class InputVerify(CompetitionMixin, TemplateView):
    template_name = 'scores/input_verify.html'


class InputApi(TargetListApi):

    def get_queryset(self):
        qs = super().get_queryset()
        return qs.prefetch_related('score')

    def get_json_data(self, entry, target):
        data = super().get_json_data(entry)
        data['score'] = {
            'arrows': serializers.score(
                competition=self.competition,
                entry=entry.competition_entry,
                score=target.score,
            )['arrows'],
            'round': serializers.round_shot(entry.session_round, entry.session_round.session),
        }
        data['scoresheetLink'] = self.request.build_absolute_uri(reverse(
            'score_sheet',
            kwargs={
                'score_id': target.score.id,
                'slug': self.competition.slug,
            },
        ))
        data['scoresheetApi'] = self.request.build_absolute_uri(reverse(
            'score_sheet_api',
            kwargs={
                'score_id': target.score.id,
                'slug': self.competition.slug,
            },
        ))
        return data

    def add_unallocated_entries(self, target_list):
        for details in target_list.values():
            details['entries_json'] = []

    def handle_action(self, data):
        raise self.UnknownAction('No actions available yet')


class ScoreSheet(CompetitionMixin, TemplateView):
    template_name = 'scores/score_sheet.html'
    admin_required = False

    def get_context_data(self, **kwargs):
        score = Score.objects.get(pk=self.kwargs['score_id'])
        context = super().get_context_data(**kwargs)
        context.update({
            'score': score,
        })
        return context


class ScoreSheetAPI(CompetitionMixin, DetailView):
    model = Score
    pk_url_kwarg = 'score_id'
    admin_required = False

    def get_queryset(self):
        qs = super().get_queryset()
        return qs.filter(target__session_entry__competition_entry__competition=self.competition)

    def render_to_response(self, context, **response_kwargs):
        score = context['object']
        return JsonResponse({
            'competition': serializers.competition(self.competition, is_admin=self.is_admin),
            'round': serializers.round_shot(
                session_round=score.target.session_entry.session_round,
                session=score.target.session_entry.session_round.session,
            ),
            'sessionId': score.target.session_entry.session_round.session_id,
            'score': serializers.score(
                competition=self.competition,
                entry=score.target.session_entry.competition_entry,
                score=score,
            )
        })


class PDFResultsRenderer(object):
    PAGE_HEIGHT = defaultPageSize[1]
    PAGE_WIDTH = defaultPageSize[0]

    def set_styles(self):
        self.styles = getSampleStyleSheet()
        self.styles['h1'].alignment = 1
        self.styles['h2'].alignment = 1

    def render_to_pdf(self, context):
        response = HttpResponse(content_type='application/pdf')
        response['Content-Disposition'] = 'filename="%s %s - %s.pdf"' % (self.competition, self.title, self.mode.name)
        self.page_width, self.page_height = defaultPageSize
        doc = SimpleDocTemplate(response, pagesize=defaultPageSize)
        self.set_styles()
        elements = self.get_elements(context['results'])
        if self.competition.sponsors.exists():
            doc.bottomMargin = 1.5 * inch
        doc.build(elements, onFirstPage=self.draw_title, onLaterPages=self.draw_title)
        return response

    def draw_title(self, canvas, doc):
        canvas.saveState()
        canvas.setFont('Helvetica-Bold', 18)
        canvas.drawCentredString(self.page_width / 2.0, self.page_height - 70, u'{0}: {1}'.format(self.competition, self.title))
        sponsors = self.competition.sponsors.all()
        if sponsors:
            canvas.drawImage(sponsors[0].logo.path, 50, 20, width=self.PAGE_WIDTH - 100, preserveAspectRatio=True, anchor='nw')
        canvas.restoreState()

    def get_elements(self, results):
        elements = []

        table_style = TableStyle([
            ('LINEBELOW', (0, 0), (-1, 0), 0.5, colors.black),
            ('RIGHTPADDING', (0, 0), (-1, -1), 3.5),
            ('LEFTPADDING', (0, 0), (-1, -1), 3.5),
        ])

        for section, categories in results.items():
            if not categories:
                continue
            elements.append(Paragraph(str(section), self.styles['h1']))

            for category, scores in categories.items():
                category_table_style = copy.copy(table_style)
                elements.append(Paragraph(str(category), self.styles['h2']))
                table_data = [section.headers]
                if not scores:
                    continue
                for i, score in enumerate(scores):
                    table_data += self.rows_from_score(scores, score, section, i, category_table_style)
                table = Table(table_data)
                table.setStyle(table_style)
                elements.append(table)

            elements.append(Spacer(0.25 * inch, 0.25 * inch))

        return elements

    def rows_from_score(self, scores, score, section, index, table_style):
        row = [score.placing]
        rows = [row]

        if getattr(score, 'missed_cut', None):
            table_style.add('BACKGROUND', (0, index + 1), (-1, index + 2), colors.lightgrey),

        team_style = copy.copy(self.styles['Normal'])
        team_style.fontName = 'Helvetica-Bold'
        if score.is_team:
            row += [Paragraph(str(score.club), team_style)]
            for member in score.team:
                rows.append([
                    None,
                    member.target.session_entry.competition_entry.archer.name,
                ] + self.mode.score_details(member, section))
        else:
            row += [
                score.target.session_entry.competition_entry.archer.name,
                ' '.join(filter(None, [score.target.session_entry.competition_entry.team_name(), '(Guest)' if score.guest else ''])),
            ]
            if self.competition.has_novices:
                if score.target.session_entry.competition_entry.novice == 'N':
                    row.append('Novice')
                else:
                    row.append(None)
            if self.competition.has_agb_age_groups and not self.competition.split_categories_on_agb_age:
                if score.target.session_entry.competition_entry.agb_age:
                    row.append(score.target.session_entry.competition_entry.get_agb_age_display())
                else:
                    row.append('')
        row += self.mode.score_details(score, section)
        return rows


class CSVResultsRenderer(object):
    def render_to_csv(self, context):
        response = HttpResponse(content_type='text/csv')
        data = []
        for section, categories in context['results'].items():
            for category, scores in categories.items():
                for score in scores:
                    row = [str(section), str(category)]
                    if getattr(score, 'team', None):
                        row += [score.club] + self.mode.score_details(score, section)
                        for member in score.team:
                            row += [
                                member.target.session_entry.competition_entry.archer.name,
                            ] + self.mode.score_details(member, section)
                    else:
                        row += [
                            score.target.session_entry.competition_entry.archer.name,
                            score.target.session_entry.competition_entry.team_name() + (' (Guest)' if score.guest else ''),
                        ]
                        if self.competition.has_novices:
                            if score.target.session_entry.competition_entry.novice == 'N':
                                row.append('Novice')
                            else:
                                row.append('')
                        if self.competition.has_agb_age_groups and not self.competition.split_categories_on_agb_age:
                            if score.target.session_entry.competition_entry.agb_age:
                                row.append(score.target.session_entry.competition_entry.get_agb_age_display())
                            else:
                                row.append('')
                        row += self.mode.score_details(score, section)
                    data.append(row)
        writer = csv.writer(response)
        writer.writerows(data)
        return response


class JSONResultsRenderer(object):
    def render_to_json(self, context):
        results = {
            'mode': {
                'id': self.mode.slug,
                'name': str(self.mode),
            },
            'resultsStatus': {
                'leaderboard': self.leaderboard,
            },
            'formats': [
                {
                    'id': 'pdf',
                    'label': 'PDF',
                    'url': self.request.build_absolute_uri(reverse(context['url_name'], kwargs={
                        'slug': self.competition.slug,
                        'mode': self.mode.slug,
                        'format': 'pdf',
                    })),
                }, {
                    'id': 'pdf-summary',
                    'label': 'PDF (top 8s)',
                    'url': self.request.build_absolute_uri(reverse(context['url_name'], kwargs={
                        'slug': self.competition.slug,
                        'mode': self.mode.slug,
                        'format': 'pdf-summary',
                    })),
                }, {
                    'id': 'csv',
                    'label': 'CSV',
                    'url': self.request.build_absolute_uri(reverse(context['url_name'], kwargs={
                        'slug': self.competition.slug,
                        'mode': self.mode.slug,
                        'format': 'csv',
                    })),
                }, {
                    'id': 'json',
                    'label': 'JSON',
                    'url': self.request.build_absolute_uri(reverse(context['url_name'], kwargs={
                        'slug': self.competition.slug,
                        'mode': self.mode.slug,
                        'format': 'json',
                    })),
                }, {
                    'id': 'html',
                    'label': 'HTML',
                    'url': self.request.build_absolute_uri(reverse(context['url_name'], kwargs={
                        'slug': self.competition.slug,
                        'mode': self.mode.slug,
                        'format': 'html',
                    })),
                },
            ],
            'results': self.mode.serialize(context['results'], self.request),
        }
        return JsonResponse(results)


class Leaderboard(ResultModeMixin, CompetitionMixin, PDFResultsRenderer, CSVResultsRenderer, JSONResultsRenderer, ListView):
    """General leaderboard/results generation.

    Strategy:
     - get the competition
     - check the mode and the format are valid
     - get the queryset of scores
     - arrange and aggregate using the ResultMode object
     - render
    """
    admin_required = False
    leaderboard = True
    title = 'Leaderboard'
    url_name = 'leaderboard'

    def get(self, request, *args, **kwargs):
        self.format = self.get_format()
        self.mode = self.get_mode()
        self.object_list = self.get_queryset()
        context = self.get_context_data(object_list=self.object_list)
        return self.render_to_response(context)

    def get_format(self):
        format = self.kwargs['format']
        if format not in ['html', 'pdf', 'pdf-summary', 'big-screen', 'csv', 'json']:
            raise Http404('No such format')
        return format

    def get_queryset(self):
        return self.get_scores()

    def get_context_data(self, **kwargs):
        kwargs['results'] = self.mode.get_results(self.competition, kwargs['object_list'], leaderboard=self.leaderboard, request=self.request)
        kwargs['mode'] = self.mode
        kwargs['url_name'] = self.url_name
        kwargs['title'] = self.title
        kwargs['leaderboard'] = self.leaderboard
        return super(Leaderboard, self).get_context_data(**kwargs)

    def render_to_response(self, context, **response_kwargs):
        results = context['results']
        if self.format == 'pdf':
            return self.render_to_pdf(context)
        elif self.format == 'pdf-summary':
            context['results'] = self.cut_results(results)
            return self.render_to_pdf(context)
        elif self.format == 'csv':
            return self.render_to_csv(context)
        elif self.format == 'json':
            return self.render_to_json(context)
        for section in results:
            for category in results[section]:
                for score in results[section][category]:
                    score.details = self.mode.score_details(score, section)
                    if getattr(score, 'team', None):
                        for archer in score.team:
                            archer.details = self.mode.score_details(archer, section)
        return super(Leaderboard, self).render_to_response(context, **response_kwargs)

    def cut_results(self, results):
        for section, categories in results.items():
            for category, scores in categories.items():
                results[section][category] = scores[:8]
        return results

    def get_template_names(self, **kwargs):
        if self.format == 'big-screen':
            return ['scores/leaderboard_big_screen.html']
        return ['scores/leaderboard.html']


class Results(Leaderboard):
    leaderboard = False
    title = 'Results'
    url_name = 'results'
    include_distance_breakdown = True

    def mode_exists(self, mode, load=False):
        if load:
            try:
                obj = self.competition.result_modes.filter(mode=mode.slug, leaderboard_only=False).get()
            except ResultsMode.DoesNotExist:
                return False, None
            else:
                return True, obj
        else:
            return self.competition.result_modes.filter(mode=mode.slug, leaderboard_only=False).exists()


class RankingsExport(ResultModeMixin, CompetitionMixin, View):
    include_distance_breakdown = True

    def get(self, request, *args, **kwargs):
        entries = self.get_entries()
        scores = self.get_scores()
        archer_details = self.archer_details(entries, scores)
        h2h_rounds = OlympicSessionRound.objects.filter(session__competition=self.competition)

        mode = self.get_mode(primary=True, mode_name='seedings' if h2h_rounds else 'by-round')
        mode.include_distance_breakdown = True  # force this for Seedings

        headings = self.get_headings(mode, has_h2h=len(h2h_rounds))
        results = mode.get_results(
            self.competition,
            scores,
            leaderboard=False,
            request=self.request,
        )
        self.annotate_round_data(mode, results, archer_details)
        archer_details = {k: v for k, v in archer_details.items() if v.get('Pos')}
        self.annotate_h2h_data(h2h_rounds, archer_details)
        response = HttpResponse(content_type='text/txt')
        response['Content-Disposition'] = 'attachment; filename="%s-rankings-export.csv"' % self.competition.slug
        writer = csv.DictWriter(response, fieldnames=headings)
        writer.writeheader()
        # Sort by round, division, class then placing
        writer.writerows(sorted(archer_details.values(), key=lambda a: (a['Round'], a['Div'], a['Class'], a['Pos'])))
        return response

    def get_entries(self):
        return CompetitionEntry.objects.filter(
            competition=self.competition,
            sessionentry__targetallocation__isnull=False,
        ).select_related('archer', 'club', 'bowstyle', 'competition')

    def get_scores(self):
        return Score.objects.filter(
            target__session_entry__competition_entry__competition=self.competition,
            retired=False,
        ).exclude(
            score=0,
            is_actual_zero=False,
        ).select_related(
            'target__session_entry__competition_entry__competition',
            'target__session_entry__competition_entry__bowstyle',
            'target__session_entry__competition_entry__archer',
            'target__session_entry__session_round__shot_round',
        ).prefetch_related(
            'arrow_set',
        )

    def get_headings(self, mode, has_h2h=False):
        headings = [
            'AGB',
            'FN',
            'LN',
            'Div',
            'Class',
            'Pos',
            'Score',
            '10s',
            'Xs',
        ]
        if has_h2h:
            headings += ['H2H Pos']
        headings += [
            'Category',
            'Canonical Category',
            'Round',
        ]
        # Assume homogeneous rounds
        rounds = mode.get_rounds(self.competition)
        n_subrounds = len(mode.get_subround_headers(rounds[0].ranking_rounds.all()[0].shot_round if has_h2h else rounds[0][0]))
        for i in range(1, n_subrounds + 1):
            headings += [
                'Distance %s' % i,
                'Arrow values %s' % i,
            ]
        return headings

    def archer_details(self, entries, scores):
        data = {}
        for entry in entries:
            data[entry.pk] = {
                'AGB': entry.archer.agb_number,
                'FN': ' '.join(entry.archer.name.split(' ')[:-1]),
                'LN': entry.archer.name.split(' ')[-1],
                'Class': entry.get_clss(simple=True),
                'Div': entry.division,
                'Category': entry.category,
                'Canonical Category': entry.canonical_category,
            }
        return data

    def annotate_round_data(self, mode, results, archers):
        for shot_round, categories in results.items():
            for category, results in categories.items():
                for result in results:
                    if hasattr(shot_round.round, 'ranking_rounds'):
                        shot_round = result
                    entry = result.target.session_entry.competition_entry
                    archers[entry.pk].update({
                        'Round': shot_round.round.codename,
                        'Pos': result.placing if not result.retired else None,
                        'Score': result.score,
                        'Xs': result.xs,
                        '10s': result.golds,
                    })

                    # TODO: use the mode more correctly to get all the headings
                    # right for Xs/10s/Golds/etc as well as the subrounds
                    n_subrounds = len(mode.get_subround_headers(shot_round.round))
                    details = mode.score_details(result, shot_round)

                    # TODO: refactor round splitting into subrounds / split
                    # rounds to be done once for result modes or arrow string
                    # exports
                    arrows_strings = []
                    if isinstance(result.source, list):
                        # Assume double 720 for now
                        arrows_strings = [
                            result.source[0].arrows_string(0, int(shot_round.round.arrows / 2)),
                            result.source[0].arrows_string(int(shot_round.round.arrows / 2), shot_round.round.arrows),
                            result.source[1].arrows_string(0, int(shot_round.round.arrows / 2)),
                            result.source[1].arrows_string(int(shot_round.round.arrows / 2), shot_round.round.arrows),
                        ]
                    elif shot_round.round.can_split:
                        arrows_strings = [
                            result.source.arrows_string(0, int(shot_round.round.arrows / 2)),
                            result.source.arrows_string(int(shot_round.round.arrows / 2), shot_round.round.arrows),
                        ]
                    elif n_subrounds > 1:
                        subrounds = mode.get_subrounds(result.source)
                        counter = 1
                        for subround in subrounds:
                            arrows_strings.append(
                                result.source.arrows_string(counter, counter + subround.arrows)
                            )
                            counter += subround.arrows
                    else:
                        arrows_strings = result.source.arrows_string()

                    for i in range(n_subrounds):
                        archers[entry.pk]['Distance %s' % (i + 1)] = details[i]
                        archers[entry.pk]['Arrow values %s' % (i + 1)] = arrows_strings[i]
        return archers

    def annotate_h2h_data(self, h2hs, archers):
        for h2h_round in h2hs:
            results = h2h_round.get_results().results
            for seeding in results:
                archers[seeding.entry_id]['H2H Pos'] = seeding.rank
        return archers


class MembershipVerification(ResultModeMixin, CompetitionMixin, View):
    def get(self, request, *args, **kwargs):
        entries = CompetitionEntry.objects.filter(competition=self.competition).select_related('archer')
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="%s-membership-verification.csv"' % self.competition.slug
        writer = csv.writer(response)
        writer.writerows([(entry.archer.agb_number,) for entry in entries])
        return response


class EntryAuthenticate(MessageMixin, RedirectView):
    permanent = False

    def dispatch(self, request, *args, **kwargs):
        try:
            self.archer = EntryUser.objects.get(uuid=kwargs['id'])
        except EntryUser.DoesNotExist:
            raise Http404
        if self.archer.competition_entry.competition.is_admin(request.user):
            self.messages.error('You are logged in already as a competition admin - you must log out before you can log in as a archer.')
            return redirect(self.archer.competition_entry.competition.get_absolute_url())
        else:
            login(request, self.archer, backend='entries.auth_backends.EntryUserAuthBackend')
        return super().dispatch(request, *args, **kwargs)

    def get_redirect_url(self, *args, **kwargs):
        return reverse('target-input')


class EntryUserRequired():
    def dispatch(self, request, *args, **kwargs):
        if '_auth_user_backend' not in request.session or not request.session['_auth_user_backend'] == 'entries.auth_backends.EntryUserAuthBackend':
            return HttpResponseNotAllowed('You need to log in as an entry')
        return super().dispatch(request, *args, **kwargs)


class TargetAPIRoot(EntryUserRequired, View):
    def get(self, request, *args, **kwargs):
        entry = request.user.competition_entry
        sessions = entry.sessionentry_set.filter(targetallocation__isnull=False).order_by('session_round__session__start')
        return JsonResponse({
            'user': entry.archer.name,
            'competition': serializers.competition(entry.competition),
            'sessions': [{
                'round': se.session_round.shot_round.name,
                'start': {
                    'iso': se.session_round.session.start,
                    'pretty': se.session_round.session.start.astimezone(zoneinfo.ZoneInfo(settings.TIME_ZONE)).strftime('%d %B %-I:%M%p'),
                },
                'target': se.targetallocation.label,
                'api': request.build_absolute_uri(
                    reverse('target-api-session', kwargs={'session': se.session_round.session_id})
                ),
            } for se in sessions],
        })


class TargetAPISession(CsrfExemptMixin, EntryUserRequired, View):
    def get_session_entry(self, entry):
        try:
            return entry.sessionentry_set.filter(
                targetallocation__isnull=False,
            ).get(session_round__session_id=self.kwargs['session'])
        except SessionEntry.DoesNotExist:
            raise Http404

    def get_targets(self, session_entry):
        return TargetAllocation.objects.filter(
            boss=session_entry.targetallocation.boss,
            session_entry__session_round=session_entry.session_round,
            session_entry__present=True,
        ).order_by('target')

    def get(self, request, *args, **kwargs):
        user_entry = request.user.competition_entry
        competition = user_entry.competition
        session_entry = self.get_session_entry(user_entry)
        # There's an assumption here that all archers are shooting the same
        # round as the logged in archer. This could cause issues with split
        # round targets, but this is very rare.
        round_shot = session_entry.session_round
        targets = self.get_targets(session_entry)

        for target in targets.filter(score__isnull=True):
            Score.objects.create(target=target)

        return JsonResponse({
            'user': user_entry.archer.name,
            'competition': serializers.competition(user_entry.competition),
            'session': {
                'id': session_entry.session_round.session.id,
                'round': serializers.round_shot(round_shot, session_entry.session_round.session),
                'start': {
                    'iso': session_entry.session_round.session.start,
                    'pretty': session_entry.session_round.session.start.strftime('%d %B %-I:%M%p'),
                },
                'api': request.build_absolute_uri(
                    reverse('target-api-session', kwargs={'session': session_entry.session_round.session_id})
                ),
            },
            'scores': [serializers.score(
                competition=competition,
                entry=target.session_entry.competition_entry,
                score=target.score,
            ) for target in targets],
        })

    def _parse_value(self, sent):
        value = {}
        if sent == 'M':
            value['arrow_value'] = 0
            value['is_x'] = False
        elif sent == 'X':
            value['arrow_value'] = 10
            value['is_x'] = True
        else:
            value['arrow_value'] = sent
            value['is_x'] = False
        return value

    def post(self, request, *args, **kwargs):
        data = json.loads(request.body)
        actions = data['actions']
        scores_to_update = set()
        for action in actions:
            if action['action'] == 'SETARROW':
                Arrow.objects.update_or_create(
                    score_id=action['score'],
                    arrow_of_round=action['arrowOfRound'],
                    defaults=self._parse_value(action['arrowValue']),
                )
                scores_to_update.add(action['score'])

        for score in scores_to_update:
            instance = Score.objects.get(pk=score)
            instance.update_score()
            instance.save()

        return JsonResponse({'status': 'ok'})


class TargetInput(MessageMixin, TemplateView):
    template_name = 'scores/target_input.html'

    def dispatch(self, request, *args, **kwargs):
        if '_auth_user_backend' not in request.session or not request.session['_auth_user_backend'] == 'entries.auth_backends.EntryUserAuthBackend':
            self.messages.error('You are not currently logged in')
            return redirect('/')
        return super().dispatch(request, *args, **kwargs)
