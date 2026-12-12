import 'core-js/actual/iterator/zip';

import React, { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

import ResultsPage from './results/ResultsPage';

const app = document.getElementById('app');
const resultsApi = app.dataset.resultsApi;

const queryClient = new QueryClient();

if (app) {
    const root = createRoot(app);
    root.render(
        <StrictMode>
            <QueryClientProvider client={ queryClient }>
                <ResultsPage resultsApi={ resultsApi } />
            </QueryClientProvider>
        </StrictMode>
    );
}
