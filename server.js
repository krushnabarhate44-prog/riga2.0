import 'dotenv/config';
import fs from 'fs';
import express from 'express';
import cors from 'cors';
import multer from 'multer';
import bcrypt from 'bcryptjs';
import path from 'path';
import { fileURLToPath } from 'url';
import db from './db.js';
import { signToken, requireAuth } from './auth.js';
import { fetchUniverse } from './liveData.js';
import { evaluateTrade } from './engine.js';
import { analyzeScreenshot } from './screenshotAnalysis.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const app = express();
const port = Number(process.env.PORT || 3000);

const dataDir = process.env.DATA_DIR
  ? path.resolve(process.env.DATA_DIR)
  : path.join(__dirname, 'data');
const uploadsDir = process.env.UPLOADS_DIR
  ? path.resolve(process.env.UPLOADS_DIR)
  : path.join(dataDir, 'uploads');

fs.mkdirSync(uploadsDir, { recursive: true });

const upload = multer({ dest: uploadsDir });

app.use(cors());
app.use(express.json({ limit: '10mb' }));
app.use('/uploads', express.static(uploadsDir));
app.use(express.static(path.join(__dirname, 'public')));

app.get('/api/health', (_req, res) => {
  res.json({ ok: true, dataDir, uploadsDir });
});

app.post('/api/auth/register', async (req, res) => {
  const { name, email, password } = req.body || {};
  if (!name || !email || !password) return res.status(400).json({ error: 'name, email, password are required' });

  const existing = db.prepare('SELECT id FROM users WHERE email = ?').get(email.trim().toLowerCase());
  if (existing) return res.status(409).json({ error: 'Email already exists' });

  const passwordHash = await bcrypt.hash(password, 10);
  const info = db.prepare('INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)').run(name.trim(), email.trim().toLowerCase(), passwordHash);
  const user = { id: info.lastInsertRowid, name: name.trim(), email: email.trim().toLowerCase() };
  res.json({ token: signToken(user), user });
});

app.post('/api/auth/login', async (req, res) => {
  const { email, password } = req.body || {};
  const user = db.prepare('SELECT * FROM users WHERE email = ?').get((email || '').trim().toLowerCase());
  if (!user) return res.status(401).json({ error: 'Invalid credentials' });

  const ok = await bcrypt.compare(password || '', user.password_hash);
  if (!ok) return res.status(401).json({ error: 'Invalid credentials' });

  res.json({ token: signToken(user), user: { id: user.id, name: user.name, email: user.email } });
});

app.get('/api/me', requireAuth, (req, res) => {
  res.json({ user: req.user });
});

app.get('/api/market', requireAuth, async (req, res) => {
  const symbols = String(process.env.DEFAULT_SYMBOLS || 'NIFTY,BANKNIFTY,RELIANCE,HDFCBANK,ICICIBANK')
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);
  const market = await fetchUniverse(symbols);
  res.json({ market });
});

app.post('/api/screenshot/analyze', requireAuth, upload.single('screenshot'), async (req, res) => {
  if (!req.file) return res.status(400).json({ error: 'Screenshot file is required' });
  const symbol = req.body.symbol || 'UNKNOWN';
  const timeframe = req.body.timeframe || '15m';
  const publicUrl = `${req.protocol}://${req.get('host')}/uploads/${req.file.filename}`;
  const analysis = await analyzeScreenshot(publicUrl, symbol, timeframe);
  res.json({ screenshotPath: `/uploads/${req.file.filename}`, analysis });
});

app.post('/api/trades/evaluate', requireAuth, async (req, res) => {
  const { marketRow, screenshotAnalysis, minScore = 70, minRR = 1.5, screenshotPath = null } = req.body || {};
  if (!marketRow) return res.status(400).json({ error: 'marketRow is required' });

  const visual = screenshotAnalysis || {
    screenshotProvided: false,
    chartReadable: false,
    candlesClean: false,
    zoneRespected: false,
    invalidationClear: false,
  };

  const engine = evaluateTrade(marketRow, visual, { minScoreForTrade: Number(minScore), minRR: Number(minRR) });

  db.prepare(`INSERT INTO trades (
    user_id, symbol, timeframe, market, decision, side, score, rr, entry, stop_loss, target,
    reasons_json, warnings_json, screenshot_path, live_price
  ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`).run(
    req.user.sub,
    marketRow.symbol,
    marketRow.timeframe,
    marketRow.market,
    engine.decision,
    engine.side,
    engine.score,
    engine.rr,
    marketRow.entry,
    marketRow.stopLoss,
    marketRow.target,
    JSON.stringify(engine.reasons),
    JSON.stringify(engine.warnings),
    screenshotPath,
    marketRow.price
  );

  res.json({ engine });
});

app.get('/api/trades/history', requireAuth, (req, res) => {
  const rows = db.prepare('SELECT * FROM trades WHERE user_id = ? ORDER BY id DESC LIMIT 100').all(req.user.sub);
  const trades = rows.map((row) => ({
    ...row,
    reasons: JSON.parse(row.reasons_json),
    warnings: JSON.parse(row.warnings_json)
  }));
  res.json({ trades });
});

app.get('*', (_req, res) => {
  res.sendFile(path.join(__dirname, 'public', 'index.html'));
});

app.listen(port, () => {
  console.log(`RIGA app running on port ${port}`);
});
