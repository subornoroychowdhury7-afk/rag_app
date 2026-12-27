# Deploying the DocQ&A Authentication Portal

The repository contains the PHP portal source code, but source code in GitHub is not a running authentication service. The frontend needs the public HTTPS origin of a separately deployed copy of this folder.

## 1. Provision the services

You need:

- A PHP 8.1+ web host with HTTPS, sessions, PDO MySQL, and mbstring.
- A MySQL-compatible database.
- The existing frontend deployed at https://rag-app-three-tau.vercel.app (or your actual production frontend origin).
- The existing FastAPI backend on Render.

Deploy the contents of auth-system/ as the PHP site's document root. Keep the .env file private; do not commit it or place it in a publicly downloadable location. The included .htaccess and router.php protect internal paths, but they are not a substitute for keeping secrets outside the document root.

## 2. Deploy the PHP portal on Render (optional)

This repository now includes a Dockerfile for the PHP portal and a second web service in the root render.yaml Blueprint. After the changes are merged into the branch used by your Render Blueprint, sync the Blueprint in the Render Dashboard. The new service is named docqa-auth and listens on Render's PORT value.

The Blueprint does not create a MySQL database. You must provide a reachable MySQL-compatible database first. You can use an existing MySQL host or provision a separate MySQL service; for a Render private MySQL service, use its internal hostname and port in DB_HOST and DB_PORT. Keep the PHP web service and private database in the same Render workspace and region if using private networking.

When Render prompts for values marked sync:false, supply DB_HOST, DB_USER, DB_PASS, RATE_LIMIT_PEPPER, and DOCQA_SSO_SECRET. Enter the exact same DOCQA_SSO_SECRET value on the existing docqa-api service. Use a strong random value for RATE_LIMIT_PEPPER as well. Do not commit either secret.

Once docqa-auth is deployed, copy its public HTTPS origin. That becomes the value of NEXT_PUBLIC_AUTH_URL in the Vercel project.

## 3. Create the database

Run auth-system/sql/schema.sql on the MySQL server. Then create a database user with access only to the auth_system database and configure that account in the portal's environment.

## 4. Configure the PHP portal

Set these environment variables in the PHP host's secret/environment settings (or in a private auth-system/.env file):

    APP_ENV=production
    DB_HOST=<database-host>
    DB_PORT=3306
    DB_NAME=auth_system
    DB_USER=<database-user>
    DB_PASS=<database-password>
    COOKIE_SECURE=true
    SESSION_IDLE_TIMEOUT=1800
    RATE_LIMIT_LOGIN_MAX=5
    RATE_LIMIT_REGISTER_MAX=5
    RATE_LIMIT_WINDOW_SEC=900
    RATE_LIMIT_LOCKOUT_SEC=900
    RATE_LIMIT_PEPPER=<random-secret-value>
    DOCQA_URL=https://rag-app-three-tau.vercel.app
    DOCQA_SSO_SECRET=<same-64-hex-character-secret-as-render>

Generate DOCQA_SSO_SECRET as 32 random bytes encoded as 64 hexadecimal characters. Set the exact same value as a private environment variable on the Render API service. Do not put this secret in any NEXT_PUBLIC_* variable or frontend file.

Set DOCQA_URL to the exact frontend production origin, including https:// and any required base path. The SSO verification endpoint derives its CORS allowlist from this value.

## 5. Connect the frontend

In the Vercel project for the Next.js frontend, add this environment variable for the Production environment:

    NEXT_PUBLIC_AUTH_URL=https://<your-php-auth-domain>

Use the PHP site's actual origin and omit a trailing slash. Then trigger a new frontend deployment. NEXT_PUBLIC_* values are included at build time, so changing the setting without rebuilding the frontend will not update the deployed JavaScript.

If you also publish through GitHub Pages, set the repository Actions variable NEXT_PUBLIC_AUTH_URL to the same PHP origin and rerun the Pages deployment workflow.

## Document privacy and migration

The FastAPI workspace API derives the account ID from the signed workspace token and applies it to every ChromaDB document operation. New uploads are tagged with that account ID; listing, retrieval, summarization, and deletion are all scoped to the same owner.

Documents uploaded before per-account isolation was deployed have no verified owner metadata. They are intentionally hidden from all accounts rather than guessed to belong to the first account. Re-upload legacy documents from the correct account after deploying this update. Do not bulk-assign old chunks to an account unless you have independently verified the owner of every document.

## 6. Verify the end-to-end flow

1. Open https://<your-php-auth-domain>/index.php?next=docqa. The portal login/register page should load over HTTPS.
2. Register a normal account and sign in. Public registration assigns the user role server-side.
3. The portal should redirect to the frontend with a short-lived SSO handoff.
4. The frontend calls /api/verify_sso.php on the PHP origin, stores the resulting short-lived workspace session in session storage, and loads documents from the Render API.
5. Confirm that Render has the same DOCQA_SSO_SECRET as the PHP portal. A mismatch causes SSO verification or workspace API authorization to fail.

## Troubleshooting

- Login/Register controls still absent: NEXT_PUBLIC_AUTH_URL was empty in the deployed frontend build, or the frontend was not redeployed after setting it.
- Browser reports a CORS error: the PHP portal's DOCQA_URL does not exactly match the frontend origin.
- Portal redirects to localhost: DOCQA_URL is missing or still set to its development default.
- SSO token invalid: the portal and Render DOCQA_SSO_SECRET values differ, or the server clocks are significantly out of sync.
- Database connection failure: check the MySQL host, database, user privileges, network allowlist, and PHP pdo_mysql extension.

Never share passwords, database credentials, SSO secrets, or hosting access tokens in GitHub issues or chat. Configure them directly in the respective hosting dashboards.
