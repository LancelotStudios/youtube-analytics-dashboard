"""Create the first admin user. Run once after setting up the database.

Usage:
    python seed_admin.py admin@example.com
"""
import sys

from app import app
from models import db, User, Channel, ChannelAccess


def seed_admin(email):
    with app.app_context():
        existing = User.query.filter_by(email=email).first()
        if existing:
            print(f'User {email} already exists (role: {existing.role})')
            sys.exit(1)

        temp_password = User.generate_temp_password()
        user = User(
            email=email,
            role='admin',
            must_change_password=True,
        )
        user.set_password(temp_password)

        # Grant access to all existing channels
        channels = Channel.query.all()
        for ch in channels:
            user.channel_access.append(ChannelAccess(channel_id=ch.id))

        db.session.add(user)
        db.session.commit()

        print(f'\nAdmin user created successfully!')
        print(f'  Email:    {email}')
        print(f'  Password: {temp_password}')
        print(f'  Channels: {len(channels)} (all)')
        print(f'\nShare this password securely. The user will be required to change it on first login.')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        print('Usage: python seed_admin.py <email>')
        sys.exit(1)
    seed_admin(sys.argv[1].strip().lower())
