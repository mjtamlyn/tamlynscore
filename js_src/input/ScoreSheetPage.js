import React from 'react';

import { ErrorBoundary } from 'react-error-boundary';

import { useQuery } from '@tanstack/react-query';

import { CompetitionContext } from '../context/CompetitionContext';
import ErrorState from '../utils/ErrorState';
import Spinner from '../utils/Spinner';

import ScoreSheet, { byDozen } from './ScoreSheet';


const ScoreSheetPage = ({ scoreApi, showHeaders = true }) => {
    const { isPending, isError, data, error } = useQuery({
        queryKey: ['scoreSheet', scoreApi],
        queryFn: async () => {
            const response = await fetch(scoreApi);
            if (!response.ok || response.status !== 200) {
                throw new Error('ScoreSheet API failed');
            }
            return response.json();
        },
        refetchInterval: 10 * 1000,  // 3 seconds
    });

    if (isPending) {
        return (
            <div className="loading">
                <Spinner />
            </div>
        );
    }

    if (isError) {
        return <ErrorState error={ error } />;
    }

    const score = data.score;
    score.round = data.round;
    score.sessionId = data.sessionId;

    return (
        <ErrorBoundary FallbackComponent={ ErrorState }>
            <CompetitionContext.Provider value={ data.competition }>
                { showHeaders && <h2>Scoresheet for { score.name }</h2> }
                { showHeaders && <h3>{ score.target } - { score.round.name }</h3> }
                <div className="target-input">
                    <ScoreSheet score={ score } initialDisplayMode={ byDozen } />
                </div>
            </CompetitionContext.Provider>
        </ErrorBoundary>
    );
};

export default ScoreSheetPage;
