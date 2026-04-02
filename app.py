import os
import json
import logging
from datetime import datetime, timedelta
from functools import wraps

from dotenv import load_dotenv
load_dotenv()

from flask import Flask, render_template, redirect, url_for, session, request, jsonify
from flask_login import LoginManager, login_required, current_user
from google_auth_oauthlib.flow import Flow
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build

from config import config
from models import db, User, Channel, ChannelAccess, OAuthToken

# ─── App Factory ─────────────────────────────────────────────────────

app = Flask(__name__)
env = os.environ.get('FLASK_ENV', 'development')
app.config.from_object(config.get(env, config['default']))
logging.basicConfig(level=logging.INFO)

# Fix for Railway reverse proxy (so request.url uses https://)
if env == 'production':
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

# Initialize extensions
db.init_app(app)
login_manager = LoginManager(app)
login_manager.login_view = 'auth.login'
login_manager.login_message = ''

# Allow HTTP for local development only
if env != 'production':
    os.environ['OAUTHLIB_INSECURE_TRANSPORT'] = '1'

CLIENT_SECRETS_FILE = os.path.join(os.path.dirname(__file__), 'client_secret.json')

SCOPES = [
    'https://www.googleapis.com/auth/yt-analytics.readonly',
    'https://www.googleapis.com/auth/yt-analytics-monetary.readonly',
    'https://www.googleapis.com/auth/youtube.readonly',
]


@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))


def admin_required(f):
    """Decorator: require admin role."""
    @wraps(f)
    @login_required
    def decorated(*args, **kwargs):
        if not current_user.is_admin:
            return render_template('error.html', error='Admin access required.'), 403
        return f(*args, **kwargs)
    return decorated


# ─── Register Blueprints ─────────────────────────────────────────────

from auth import auth_bp
from admin import admin_bp
app.register_blueprint(auth_bp)
app.register_blueprint(admin_bp)


# ─── Jinja Filters & Globals ────────────────────────────────────────

def format_number(value):
    try:
        return f'{int(value):,}'
    except (ValueError, TypeError):
        return str(value)


def format_signed(value):
    try:
        v = int(value)
        return f'+{v:,}' if v > 0 else f'{v:,}'
    except (ValueError, TypeError):
        return str(value)


TRAFFIC_SOURCE_LABELS = {
    'BROWSE': 'Homepage / Browse',
    'BROWSE_FEATURES': 'Homepage / Browse',
    'RELATED': 'Suggested Videos',
    'SUGGESTED': 'Suggested Videos',
    'SUGGESTED_VIDEO': 'Suggested Videos',
    'YT_SEARCH': 'YouTube Search',
    'EXT_URL': 'External Websites',
    'EXTERNAL': 'External Websites',
    'NOTIFICATION': 'Notifications',
    'PLAYLIST': 'Playlists',
    'SUBSCRIBER': 'Subscriber Feed',
    'NO_LINK_OTHER': 'Direct / Other',
    'NO_LINK_EMBEDDED': 'Direct / Other',
    'ANNOTATION': 'Annotations',
    'END_SCREEN': 'End Screens',
    'CAMPAIGN_CARD': 'Cards',
    'SHORTS': 'Shorts Feed',
    'YT_CHANNEL': 'Channel Page',
    'YT_OTHER_PAGE': 'Other YouTube Pages',
}


def format_source(value):
    return TRAFFIC_SOURCE_LABELS.get(value, value.replace('_', ' ').title())


app.jinja_env.filters['format_number'] = format_number
app.jinja_env.filters['format_signed'] = format_signed
app.jinja_env.filters['format_source'] = format_source

from markupsafe import Markup


def metric_card(label, value, delta, target=None):
    direction = delta.get('direction', 'flat')
    pct = delta.get('pct', 0)
    if direction == 'up':
        arrow = '&#x25B2;'
        css = 'delta-up'
    elif direction == 'down':
        arrow = '&#x25BC;'
        css = 'delta-down'
    else:
        arrow = '&#x2013;'
        css = 'delta-flat'

    target_html = ''
    if target:
        target_html = f'<div class="target">Target: {target}</div>'

    return Markup(f'''
    <div class="metric-card">
        <div class="metric-label">{label}</div>
        <div class="metric-value">{value}</div>
        <div class="metric-delta {css}">{arrow} {abs(pct)}%</div>
        {target_html}
    </div>
    ''')


app.jinja_env.globals['metric_card'] = metric_card


# ─── Database-backed Channel & Token Management ─────────────────────

def get_channels_for_user(user):
    """Get channels this user can access. Admins see all."""
    if user.is_admin:
        channels = Channel.query.all()
    else:
        channel_ids = [ca.channel_id for ca in user.channel_access]
        channels = Channel.query.filter(Channel.id.in_(channel_ids)).all() if channel_ids else []
    return {ch.id: {'name': ch.name, 'thumbnail': ch.thumbnail} for ch in channels}


def get_credentials_for_channel(channel_id):
    """Load Google OAuth credentials for a channel from the database."""
    token_record = OAuthToken.query.get(channel_id)
    if not token_record:
        return None
    try:
        token_info = json.loads(token_record.token_data)
        creds = Credentials.from_authorized_user_info(token_info, SCOPES)
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
            token_record.token_data = creds.to_json()
            db.session.commit()
        return creds if creds and creds.valid else None
    except Exception as e:
        app.logger.warning(f'Credential load failed for {channel_id}: {e}')
        return None


def save_credentials_for_channel(channel_id, creds):
    """Save Google OAuth credentials for a channel to the database."""
    token_record = OAuthToken.query.get(channel_id)
    if token_record:
        token_record.token_data = creds.to_json()
    else:
        token_record = OAuthToken(channel_id=channel_id, token_data=creds.to_json())
        db.session.add(token_record)
    db.session.commit()


def get_active_channel_id(user):
    """Get the currently selected channel ID, respecting user access."""
    channels = get_channels_for_user(user)
    channel_id = session.get('active_channel')
    if channel_id and channel_id in channels:
        return channel_id
    if channels:
        first = list(channels.keys())[0]
        session['active_channel'] = first
        return first
    return None


def get_oauth_flow():
    """Create an OAuth flow using file or env vars."""
    redirect_uri = app.config['OAUTH_REDIRECT_URI']

    # In production, use env vars instead of client_secret.json
    if app.config.get('GOOGLE_CLIENT_ID') and app.config.get('GOOGLE_CLIENT_SECRET'):
        client_config = {
            'web': {
                'client_id': app.config['GOOGLE_CLIENT_ID'],
                'client_secret': app.config['GOOGLE_CLIENT_SECRET'],
                'auth_uri': 'https://accounts.google.com/o/oauth2/auth',
                'token_uri': 'https://oauth2.googleapis.com/token',
                'redirect_uris': [redirect_uri],
            }
        }
        return Flow.from_client_config(client_config, scopes=SCOPES, redirect_uri=redirect_uri)
    elif os.path.exists(CLIENT_SECRETS_FILE):
        return Flow.from_client_secrets_file(CLIENT_SECRETS_FILE, scopes=SCOPES, redirect_uri=redirect_uri)
    else:
        return None


# ─── YouTube API Functions ───────────────────────────────────────────

def get_date_ranges():
    today = datetime.now().date()
    end_date = today - timedelta(days=3)
    start_date = end_date - timedelta(days=6)
    prior_end = start_date - timedelta(days=1)
    prior_start = prior_end - timedelta(days=6)
    return {
        'current': {'start': start_date.isoformat(), 'end': end_date.isoformat()},
        'prior': {'start': prior_start.isoformat(), 'end': prior_end.isoformat()},
    }


def fetch_analytics(creds, start_date, end_date, metrics, dimensions=None):
    yta = build('youtubeAnalytics', 'v2', credentials=creds)
    params = {
        'ids': 'channel==MINE',
        'startDate': start_date,
        'endDate': end_date,
        'metrics': metrics,
    }
    if dimensions:
        params['dimensions'] = dimensions
    return yta.reports().query(**params).execute()


def fetch_channel_info(creds):
    yt = build('youtube', 'v3', credentials=creds)
    response = yt.channels().list(part='snippet,statistics', mine=True).execute()
    if response.get('items'):
        channel = response['items'][0]
        return {
            'id': channel['id'],
            'name': channel['snippet']['title'],
            'thumbnail': channel['snippet']['thumbnails']['default']['url'],
            'subscribers': int(channel['statistics'].get('subscriberCount', 0)),
        }
    return {'id': '', 'name': 'Unknown', 'thumbnail': '', 'subscribers': 0}


def fetch_all_metrics(creds):
    ranges = get_date_ranges()
    data = {'date_range': ranges, 'current': {}, 'prior': {}, 'deltas': {}}

    # Bucket 1: Executive Vital Signs
    vital_metrics = 'views,estimatedMinutesWatched,subscribersGained,subscribersLost,estimatedRevenue'
    for period in ['current', 'prior']:
        r = ranges[period]
        result = fetch_analytics(creds, r['start'], r['end'], vital_metrics)
        row = result.get('rows', [[0, 0, 0, 0, 0]])[0]
        data[period]['views'] = row[0]
        data[period]['watch_time_hours'] = round(row[1] / 60, 1)
        data[period]['subs_gained'] = row[2]
        data[period]['subs_lost'] = row[3]
        data[period]['net_subs'] = row[2] - row[3]
        data[period]['revenue'] = round(row[4], 2)
        data[period]['rpm'] = round((row[4] / row[0]) * 1000, 2) if row[0] > 0 else 0

    # Bucket 2: Packaging & Funnel
    for period in ['current', 'prior']:
        r = ranges[period]
        try:
            imp_result = fetch_analytics(creds, r['start'], r['end'], 'views', dimensions='insightTrafficSourceType')
            traffic = {}
            for row in imp_result.get('rows', []):
                traffic[row[0]] = row[1]
            data[period]['traffic_sources'] = traffic
            data[period]['browse_views'] = traffic.get('BROWSE', 0) or traffic.get('BROWSE_FEATURES', 0)
            data[period]['suggested_views'] = traffic.get('RELATED', 0) or traffic.get('SUGGESTED', 0) or traffic.get('SUGGESTED_VIDEO', 0)
        except Exception as e:
            app.logger.warning(f'Traffic source fetch failed: {e}')
            data[period]['traffic_sources'] = {}
            data[period]['browse_views'] = 0
            data[period]['suggested_views'] = 0

    # Retention metrics
    for period in ['current', 'prior']:
        r = ranges[period]
        try:
            ctr_result = fetch_analytics(creds, r['start'], r['end'], 'views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage')
            row = ctr_result.get('rows', [[0, 0, 0, 0]])[0]
            data[period]['avg_view_duration_sec'] = row[2]
            mins = int(row[2]) // 60
            secs = int(row[2]) % 60
            data[period]['avg_view_duration'] = f'{mins}:{secs:02d}'
            data[period]['avg_view_percentage'] = round(row[3], 1)
        except Exception as e:
            app.logger.warning(f'Retention fetch failed: {e}')
            data[period]['avg_view_duration_sec'] = 0
            data[period]['avg_view_duration'] = '0:00'
            data[period]['avg_view_percentage'] = 0

    # Likes & Shares
    for period in ['current', 'prior']:
        r = ranges[period]
        try:
            imp_result = fetch_analytics(creds, r['start'], r['end'], 'views,likes,dislikes,shares')
            row = imp_result.get('rows', [[0, 0, 0, 0]])[0]
            data[period]['likes'] = row[1]
            data[period]['shares'] = row[3]
        except Exception:
            data[period]['likes'] = 0
            data[period]['shares'] = 0

    # Bucket 4: Returning vs New Viewers
    for period in ['current', 'prior']:
        r = ranges[period]
        try:
            audience_result = fetch_analytics(creds, r['start'], r['end'], 'views', dimensions='audienceType')
            new_viewers = 0
            returning_viewers = 0
            for row in audience_result.get('rows', []):
                if row[0] == 'NEW_VIEWER':
                    new_viewers = row[1]
                elif row[0] == 'RETURNING_VIEWER':
                    returning_viewers = row[1]
            total = new_viewers + returning_viewers
            data[period]['new_viewers'] = new_viewers
            data[period]['returning_viewers'] = returning_viewers
            data[period]['return_rate'] = round((returning_viewers / total) * 100, 1) if total > 0 else 0
        except Exception as e:
            app.logger.warning(f'Audience type fetch failed: {e}')
            data[period]['new_viewers'] = 0
            data[period]['returning_viewers'] = 0
            data[period]['return_rate'] = 0

    # Calculate Deltas
    delta_fields = [
        'views', 'watch_time_hours', 'net_subs', 'revenue', 'rpm',
        'browse_views', 'suggested_views',
        'avg_view_duration_sec', 'avg_view_percentage',
        'new_viewers', 'returning_viewers', 'return_rate',
        'likes', 'shares',
    ]
    for field in delta_fields:
        curr = data['current'].get(field, 0)
        prev = data['prior'].get(field, 0)
        if prev != 0:
            pct = round(((curr - prev) / abs(prev)) * 100, 1)
        elif curr > 0:
            pct = 100.0
        else:
            pct = 0.0
        data['deltas'][field] = {
            'value': round(curr - prev, 2) if isinstance(curr, float) else curr - prev,
            'pct': pct,
            'direction': 'up' if pct > 0 else ('down' if pct < 0 else 'flat'),
        }

    return data


# ─── Routes ──────────────────────────────────────────────────────────

@app.route('/')
@login_required
def index():
    if current_user.must_change_password:
        return redirect(url_for('auth.change_password'))

    channels = get_channels_for_user(current_user)
    if not channels:
        if current_user.is_admin:
            return render_template('login.html')  # "Connect your first channel" page
        return render_template('error.html', error='No channels have been assigned to your account. Ask an admin to grant you access.')

    channel_id = get_active_channel_id(current_user)
    creds = get_credentials_for_channel(channel_id)
    if not creds:
        if current_user.is_admin:
            return render_template('error.html', error=f'OAuth token expired for this channel. Please re-authenticate by clicking Add Channel.')
        return render_template('error.html', error='Channel authentication has expired. Ask an admin to re-connect this channel.')

    try:
        channel = fetch_channel_info(creds)
        metrics = fetch_all_metrics(creds)
        return render_template(
            'dashboard.html',
            channel=channel,
            metrics=metrics,
            channels=channels,
            active_channel=channel_id,
            user=current_user,
        )
    except Exception as e:
        app.logger.error(f'Dashboard error: {e}')
        return render_template('error.html', error=str(e))


@app.route('/switch/<channel_id>')
@login_required
def switch_channel(channel_id):
    channels = get_channels_for_user(current_user)
    if channel_id in channels:
        session['active_channel'] = channel_id
    return redirect(url_for('index'))


@app.route('/auth/youtube')
@admin_required
def youtube_auth():
    flow = get_oauth_flow()
    if not flow:
        return render_template('error.html', error='OAuth not configured. Add client_secret.json or set GOOGLE_CLIENT_ID/GOOGLE_CLIENT_SECRET env vars.')
    auth_url, state = flow.authorization_url(
        access_type='offline',
        include_granted_scopes='true',
        prompt='consent',
    )
    session['oauth_state'] = state
    session['code_verifier'] = flow.code_verifier
    return redirect(auth_url)


@app.route('/oauth2callback')
@admin_required
def oauth2callback():
    try:
        flow = get_oauth_flow()
        flow.code_verifier = session.get('code_verifier')
        flow.fetch_token(authorization_response=request.url)
        creds = flow.credentials
    except Exception as e:
        app.logger.error(f'OAuth token exchange failed: {e}')
        return render_template('error.html', error=f'OAuth token exchange failed: {e}')

    try:
        yt = build('youtube', 'v3', credentials=creds)
        response = yt.channels().list(part='snippet,statistics', mine=True).execute()
        if response.get('items'):
            ch = response['items'][0]
            channel_id = ch['id']

            # Add or update channel in database
            channel = Channel.query.get(channel_id)
            if channel:
                channel.name = ch['snippet']['title']
                channel.thumbnail = ch['snippet']['thumbnails']['default']['url']
            else:
                channel = Channel(
                    id=channel_id,
                    name=ch['snippet']['title'],
                    thumbnail=ch['snippet']['thumbnails']['default']['url'],
                )
                db.session.add(channel)

            save_credentials_for_channel(channel_id, creds)
            db.session.commit()
            session['active_channel'] = channel_id
            app.logger.info(f'Added/updated channel: {channel.name} ({channel_id})')
        else:
            return render_template('error.html', error='No YouTube channel found for this account.')
    except Exception as e:
        return render_template('error.html', error=f'Failed to fetch channel info: {e}')

    return redirect(url_for('index'))


@app.route('/remove/<channel_id>')
@admin_required
def remove_channel(channel_id):
    channel = Channel.query.get(channel_id)
    if channel:
        db.session.delete(channel)  # Cascades to access + token
        db.session.commit()
    if session.get('active_channel') == channel_id:
        session.pop('active_channel', None)
    return redirect(url_for('index'))


@app.route('/api/metrics')
@login_required
def api_metrics():
    channel_id = get_active_channel_id(current_user)
    if not channel_id:
        return jsonify({'error': 'No channel available'}), 401
    creds = get_credentials_for_channel(channel_id)
    if not creds:
        return jsonify({'error': 'Not authenticated'}), 401
    try:
        channel = fetch_channel_info(creds)
        metrics = fetch_all_metrics(creds)
        return jsonify({'channel': channel, 'metrics': metrics})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ─── One-time Setup Route (creates first admin, then disables itself) ──

@app.route('/setup', methods=['GET', 'POST'])
def setup():
    """One-time admin setup. Only works when no users exist."""
    if User.query.count() > 0:
        return render_template('error.html', error='Setup already completed. Users exist.')

    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        if not email:
            return render_template('error.html', error='Email is required.')
        temp_password = User.generate_temp_password()
        user = User(email=email, role='admin', must_change_password=True)
        user.set_password(temp_password)
        db.session.add(user)
        db.session.commit()
        return f'''
        <div style="font-family:sans-serif;background:#0f0f0f;color:#f1f1f1;min-height:100vh;display:flex;align-items:center;justify-content:center;">
        <div style="background:#1a1a1a;border:1px solid #333;border-radius:16px;padding:48px;max-width:500px;text-align:center;">
        <h1>Admin Created!</h1>
        <p style="color:#aaa;margin:16px 0;">Save these credentials:</p>
        <p style="font-size:18px;"><strong>Email:</strong> {email}</p>
        <p style="font-size:18px;font-family:monospace;background:#0f0f0f;padding:12px;border-radius:8px;margin:12px 0;"><strong>Password:</strong> {temp_password}</p>
        <p style="color:#ff9500;font-size:14px;">You will be required to change this password on first login.</p>
        <a href="/login" style="display:inline-block;background:#ff0000;color:#fff;padding:14px 32px;border-radius:8px;text-decoration:none;margin-top:16px;font-weight:600;">Go to Login</a>
        </div></div>
        '''

    return '''
    <div style="font-family:sans-serif;background:#0f0f0f;color:#f1f1f1;min-height:100vh;display:flex;align-items:center;justify-content:center;">
    <div style="background:#1a1a1a;border:1px solid #333;border-radius:16px;padding:48px;max-width:440px;text-align:center;">
    <h1>First-Time Setup</h1>
    <p style="color:#aaa;margin:16px 0;">Create your admin account.</p>
    <form method="POST" style="margin-top:24px;">
    <input type="email" name="email" placeholder="admin@example.com" required
           style="width:100%;padding:12px;background:#0f0f0f;border:1px solid #383838;border-radius:8px;color:#f1f1f1;font-size:15px;margin-bottom:16px;">
    <button type="submit" style="width:100%;padding:14px;background:#ff0000;color:#fff;border:none;border-radius:8px;font-size:16px;font-weight:600;cursor:pointer;">Create Admin Account</button>
    </form>
    </div></div>
    '''


# ─── Database Init ───────────────────────────────────────────────────

with app.app_context():
    db.create_all()


if __name__ == '__main__':
    app.run(debug=True, port=5004)
