// Standalone test harness: no database and no production server startup.
import express from 'express';
import { createResearchRouter } from '../../src/research-inference.js';
const app = express();
app.use('/api/v1/research', createResearchRouter());
const server = app.listen(Number(process.env.PORT), '127.0.0.1');
process.on('SIGTERM', () => server.close());
