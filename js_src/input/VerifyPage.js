import React from 'react';

import { ErrorBoundary } from 'react-error-boundary';

import { useQuery } from '@tanstack/react-query';

import { CompetitionContext } from '../context/CompetitionContext';
import ErrorState from '../utils/ErrorState';
import Spinner from '../utils/Spinner';

import VerifySession from './VerifySession';


const VerifyPage = ({ inputApi }) => {
    const { isPending, isError, data, error } = useQuery({ 
        queryKey: ['inputApi'],
        queryFn: async () => {
            const response = await fetch(inputApi);
            if (!response.ok || response.status !== 200) {
                throw new Error('TargetList API failed');
            }
            return response.json();
        },
        refetchInterval: 3 * 1000,  // 3 seconds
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

    const sessions = data.targetList.map((session) => {
        return <VerifySession session={ session } key={ session.id } />;
    });

    return (
        <ErrorBoundary FallbackComponent={ ErrorState }>
            <CompetitionContext.Provider value={ data.competition }>
                <h2>Verify Scores</h2>
                { sessions }
            </CompetitionContext.Provider>
        </ErrorBoundary>
    );
};

export default VerifyPage;
