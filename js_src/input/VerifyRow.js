import React, { useState } from 'react';

import { getElevenCount, getHitCount, getGoldCount, getXCount, getRunningTotal } from './utils';

import ScoreSheetPage from '../input/ScoreSheetPage';


const VerifyRow = ({ target, archer, bossEnd }) => {
    const [showScoresheet, setShowScoresheet] = useState(false);

    let roundComplete = false;
    if (archer.score.round.totalArrows === archer.score.arrows.length) {
        roundComplete = true;
    }
    const DNS = !archer.score.arrows.length || getRunningTotal(archer.score) === 0;

    if (DNS) {
        return (
            <tr className="incomplete">
                <td>{ target }</td>
                <td>{ archer.name }</td>
                <td>DNS</td>
            </tr>
        );
    }

    const toggleScoresheet = (e) => {
        e.preventDefault();
        setShowScoresheet(!showScoresheet);
    }

    let scoresheet = null;
    if (showScoresheet && archer.scoresheetApi) {
        scoresheet = (
            <tr>
                <td colSpan="100">
                    <ScoreSheetPage scoreApi={ archer.scoresheetApi } showHeaders={ false } />
                </td>
            </tr>
        );
    }

    return <>
        <tr className={ (bossEnd ? "boss-end " : " ") + (roundComplete ? "complete" : "incomplete") }>
            <td>{ target }</td>
            <td>{ archer.name }</td>
            <td>{ getRunningTotal(archer.score) }</td>
            { archer.score.round.resultsOptions.hasHits &&
                <td className="archers__score__grand-total">
                    { getHitCount(archer.score) }
                </td>
            }
            { archer.score.round.resultsOptions.hasElevens &&
                <td className="archers__score__grand-total">
                    { getElevenCount(archer.score) }
                </td>
            }
            { archer.score.round.resultsOptions.hasXs && !archer.score.round.resultsOptions.xsAre10s &&
                <td className="archers__score__grand-total">
                    { getXCount(archer.score) }
                </td>
            }
            { archer.score.round.resultsOptions.hasGolds &&
                <td className="archers__score__grand-total">
                    { getGoldCount(archer.score) }
                </td>
            }
            { archer.score.round.resultsOptions.hasXs && archer.score.round.resultsOptions.xsAre10s &&
                <td className="archers__score__grand-total">
                    { getXCount(archer.score) }
                </td>
            }
            <td>
                <a href={ archer.scoresheetLink } onClick={ toggleScoresheet } className="results-list__score-sheet" />
            </td>
        </tr>
        { scoresheet }
    </>;
};

export default VerifyRow;
