RIGA Pro Full Stack - Render Deployment

Files added for Render:
- render.yaml
- .gitignore
- README-RENDER.txt

Why these changes were needed:
- Render web services use an ephemeral filesystem by default.
- Persistent data such as SQLite and uploaded screenshots must live on a mounted disk.
- This package uses /var/data on Render for the database and uploads folder.

Deploy steps:
1. Create a new GitHub repository and upload this project.
2. In Render, choose New > Blueprint and connect the repository.
3. Render will detect render.yaml and propose one Node web service.
4. Keep the plan on Starter or higher if you want the persistent disk to work.
5. In the service settings, set these secret values:
   - ALPHA_VANTAGE_API_KEY
   - OPENAI_API_KEY
6. Deploy.

What Render will configure from render.yaml:
- Node web service
- Build command: npm install
- Start command: npm start
- Health check: /api/health
- Persistent disk mounted at /var/data
- Generated JWT secret

Important notes:
- Free Render web services do not support persistent disks, so SQLite history and uploads would not persist there.
- If you want durable data on a free-tier-style setup, move from SQLite to Render Postgres.
- This package keeps SQLite because that matches your current app structure.

After deploy:
- Open your onrender.com URL
- Register a user
- Test market loading
- Upload a screenshot
- Check trade history
