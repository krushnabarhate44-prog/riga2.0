RIGA Pro Full Stack

What this version adds:
- Live market API hookup via Alpha Vantage
- Login and auth with JWT
- Trade history saved in SQLite database
- Automatic screenshot analysis via OpenAI Responses API

Setup:
1. Install Node.js 18+
2. Open terminal in this folder
3. Copy .env.example to .env
4. Fill in:
   - JWT_SECRET
   - ALPHA_VANTAGE_API_KEY
   - OPENAI_API_KEY
5. Run:
   npm install
   npm start
6. Open http://localhost:3000

Notes:
- If ALPHA_VANTAGE_API_KEY is missing or unsupported for a symbol, the app falls back to sample data.
- If OPENAI_API_KEY is missing or analysis fails, screenshot analysis returns a safe NO-TRADE style fallback.
- Database file is created automatically as riga.sqlite

Main files:
- server.js
- db.js
- auth.js
- engine.js
- liveData.js
- screenshotAnalysis.js
- public/index.html
