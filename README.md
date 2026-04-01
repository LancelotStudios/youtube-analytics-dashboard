# YouTube Analytics Dashboard

Automated executive reporting tool for YouTube channels. Pulls data from the YouTube Analytics API and displays it in a clean dashboard organized into 4 metric buckets:

1. **Executive Vital Signs** — Views, Watch Time, Subscribers, Revenue, RPM
2. **Packaging & Funnel** — Traffic Sources (Homepage, Suggested, Search), Likes, Shares
3. **Content Quality** — Average View Duration, Average % Viewed
4. **Boutique Loyalty** — New vs Returning Viewers, Return Rate

All metrics show a 7-day trailing window compared to the prior 7 days, with the 48-hour YouTube data lag accounted for.

---

## Google Cloud Setup (one-time, ~10 minutes)

### Step 1: Create a Google Cloud Project

1. Go to [console.cloud.google.com](https://console.cloud.google.com/)
2. Click the project dropdown at the top → **New Project**
3. Name it something like `youtube-analytics-dashboard` → **Create**
4. Make sure the new project is selected in the dropdown

### Step 2: Enable the APIs

1. Go to **APIs & Services → Library** (left sidebar)
2. Search for and enable each of these:
   - **YouTube Analytics API**
   - **YouTube Data API v3**

### Step 3: Configure the OAuth Consent Screen

1. Go to **APIs & Services → OAuth consent screen**
2. Select **External** → **Create**
3. Fill in:
   - App name: `YouTube Analytics Dashboard`
   - User support email: your email
   - Developer contact email: your email
4. Click **Save and Continue**
5. On the **Scopes** page, click **Add or Remove Scopes** and add:
   - `https://www.googleapis.com/auth/yt-analytics.readonly`
   - `https://www.googleapis.com/auth/yt-analytics-monetary.readonly`
   - `https://www.googleapis.com/auth/youtube.readonly`
6. Click **Save and Continue** through the rest

### Step 4: Add Yourself as a Test User

1. On the **Test users** page, click **Add Users**
2. Enter the Gmail/Google account email that owns the YouTube channel
3. Save

### Step 5: Create OAuth Credentials

1. Go to **APIs & Services → Credentials**
2. Click **+ Create Credentials → OAuth client ID**
3. Application type: **Web application**
4. Name: `YouTube Dashboard`
5. Under **Authorized redirect URIs**, add:
   ```
   http://localhost:5004/oauth2callback
   ```
6. Click **Create**
7. Click **Download JSON** on the popup
8. Rename the downloaded file to `client_secret.json`
9. Move it into this project folder (next to `app.py`)

---

## Running the App

```bash
# Install dependencies
pip install -r requirements.txt

# Run the app
python app.py
```

Open [http://localhost:5004](http://localhost:5004) and click **Sign in with YouTube**.

On the first sign-in, Google will show a warning because the app is in "Testing" mode — click **Advanced → Go to YouTube Analytics Dashboard (unsafe)**. This is normal for local development apps.

---

## Important Notes

- **Data lag:** YouTube Analytics data is delayed 24-48 hours. The dashboard offsets by 3 days to ensure accurate numbers.
- **Revenue:** Requires the channel to be in the YouTube Partner Program. If not monetized, revenue and RPM will show $0.
- **A/B Thumbnails:** Native A/B test data is not available via the API — check YouTube Studio manually.
- **Retention curves:** Second-by-second retention graphs are not available via the API — screenshot from YouTube Studio.
- **Token storage:** Your OAuth token is saved locally in `token.json`. Do not commit this file.

---

## Files

```
app.py              — Flask app, OAuth flow, API fetching, routes
client_secret.json  — Your Google OAuth credentials (you provide this)
token.json          — Auto-generated after first sign-in (gitignored)
templates/
  login.html        — Sign-in page
  dashboard.html    — Main metrics dashboard
  error.html        — Error display page
requirements.txt    — Python dependencies
```
