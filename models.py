import secrets
from datetime import datetime

from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()


class User(UserMixin, db.Model):
    __tablename__ = 'users'

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default='viewer')  # 'admin' or 'viewer'
    must_change_password = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    invited_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)

    # Relationships
    channel_access = db.relationship('ChannelAccess', backref='user', cascade='all, delete-orphan')

    def set_password(self, password):
        self.password_hash = generate_password_hash(password, method='pbkdf2:sha256')

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @property
    def is_admin(self):
        return self.role == 'admin'

    @staticmethod
    def generate_temp_password():
        """Generate a strong 20-character temporary password."""
        return secrets.token_urlsafe(15)  # ~20 chars

    def get_accessible_channel_ids(self):
        """Return list of channel IDs this user can access."""
        if self.is_admin:
            return [ch.id for ch in Channel.query.all()]
        return [ca.channel_id for ca in self.channel_access]


class Channel(db.Model):
    __tablename__ = 'channels'

    id = db.Column(db.String(64), primary_key=True)  # YouTube channel ID
    name = db.Column(db.String(255), nullable=False)
    thumbnail = db.Column(db.String(512))

    # Relationships
    access = db.relationship('ChannelAccess', backref='channel', cascade='all, delete-orphan')
    token = db.relationship('OAuthToken', backref='channel', uselist=False, cascade='all, delete-orphan')


class ChannelAccess(db.Model):
    __tablename__ = 'channel_access'

    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    channel_id = db.Column(db.String(64), db.ForeignKey('channels.id', ondelete='CASCADE'), primary_key=True)


class OAuthToken(db.Model):
    __tablename__ = 'oauth_tokens'

    channel_id = db.Column(db.String(64), db.ForeignKey('channels.id', ondelete='CASCADE'), primary_key=True)
    token_data = db.Column(db.Text, nullable=False)  # JSON blob of Google credentials
