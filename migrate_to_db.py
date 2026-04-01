"""One-time migration: move channels.json and tokens/*.json into the SQLite database."""
import os
import json
import sys

# Set up Flask app context
from app import app
from models import db, Channel, OAuthToken

CHANNELS_FILE = os.path.join(os.path.dirname(__file__), 'channels.json')
TOKENS_DIR = os.path.join(os.path.dirname(__file__), 'tokens')


def migrate():
    with app.app_context():
        # Migrate channels
        if os.path.exists(CHANNELS_FILE):
            with open(CHANNELS_FILE, 'r') as f:
                channels = json.load(f)

            for channel_id, info in channels.items():
                existing = Channel.query.get(channel_id)
                if not existing:
                    ch = Channel(
                        id=channel_id,
                        name=info.get('name', 'Unknown'),
                        thumbnail=info.get('thumbnail', ''),
                    )
                    db.session.add(ch)
                    print(f'  Migrated channel: {info.get("name")} ({channel_id})')
                else:
                    print(f'  Channel already exists: {existing.name} ({channel_id})')

            db.session.commit()
        else:
            print('  No channels.json found, skipping.')

        # Migrate tokens
        if os.path.exists(TOKENS_DIR):
            for filename in os.listdir(TOKENS_DIR):
                if not filename.endswith('.json'):
                    continue
                channel_id = filename.replace('.json', '')
                token_path = os.path.join(TOKENS_DIR, filename)

                existing = OAuthToken.query.get(channel_id)
                if not existing:
                    with open(token_path, 'r') as f:
                        token_data = f.read()
                    token = OAuthToken(channel_id=channel_id, token_data=token_data)
                    db.session.add(token)
                    print(f'  Migrated token for: {channel_id}')
                else:
                    print(f'  Token already exists for: {channel_id}')

            db.session.commit()
        else:
            print('  No tokens/ directory found, skipping.')

        print('\nMigration complete!')


if __name__ == '__main__':
    print('Migrating file-based data to database...\n')
    migrate()
