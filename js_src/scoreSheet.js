import React, { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

import ScoreSheetPage from './input/ScoreSheetPage';

const app = document.getElementById('app');
const scoreApi = app.dataset.scoreApi;

const queryClient = new QueryClient();

if (app) {
    const root = createRoot(app);
    root.render(
        <StrictMode>
            <QueryClientProvider client={ queryClient }>
                <ScoreSheetPage scoreApi={ scoreApi } />
            </QueryClientProvider>
        </StrictMode>
    );
}

