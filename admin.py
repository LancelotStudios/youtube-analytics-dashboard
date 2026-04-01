from functools import wraps
from flask import Blueprint, render_template, redirect, url_for, request, flash, jsonify
from flask_login import login_required, current_user
from models import db, User, Channel, ChannelAccess

admin_bp = Blueprint('admin', __name__, url_prefix='/admin')


def admin_required(f):
    @wraps(f)
    @login_required
    def decorated(*args, **kwargs):
        if not current_user.is_admin:
            return render_template('error.html', error='Admin access required.'), 403
        return f(*args, **kwargs)
    return decorated


@admin_bp.route('/')
@admin_required
def panel():
    users = User.query.order_by(User.created_at.desc()).all()
    channels = Channel.query.order_by(Channel.name).all()

    # Build access map: user_id -> set of channel_ids
    access_map = {}
    for user in users:
        access_map[user.id] = {ca.channel_id for ca in user.channel_access}

    return render_template('admin.html', users=users, channels=channels, access_map=access_map)


@admin_bp.route('/invite', methods=['POST'])
@admin_required
def invite():
    email = request.form.get('email', '').strip().lower()
    role = request.form.get('role', 'viewer')

    if not email:
        flash('Email is required.', 'error')
        return redirect(url_for('admin.panel'))

    if role not in ('admin', 'viewer'):
        role = 'viewer'

    existing = User.query.filter_by(email=email).first()
    if existing:
        flash(f'{email} already exists.', 'error')
        return redirect(url_for('admin.panel'))

    temp_password = User.generate_temp_password()
    user = User(
        email=email,
        role=role,
        must_change_password=True,
        invited_by=current_user.id,
    )
    user.set_password(temp_password)

    # If admin, grant access to all channels
    if role == 'admin':
        channels = Channel.query.all()
        for ch in channels:
            user.channel_access.append(ChannelAccess(channel_id=ch.id))

    db.session.add(user)
    db.session.commit()

    flash(f'Invited {email} as {role}. Temporary password: {temp_password}', 'invite_success')
    return redirect(url_for('admin.panel'))


@admin_bp.route('/role/<int:user_id>', methods=['POST'])
@admin_required
def change_role(user_id):
    user = User.query.get_or_404(user_id)
    new_role = request.form.get('role', 'viewer')

    if new_role not in ('admin', 'viewer'):
        new_role = 'viewer'

    # Prevent demoting the last admin
    if user.is_admin and new_role == 'viewer':
        admin_count = User.query.filter_by(role='admin').count()
        if admin_count <= 1:
            flash('Cannot demote the last admin.', 'error')
            return redirect(url_for('admin.panel'))

    user.role = new_role
    db.session.commit()
    flash(f'Changed {user.email} to {new_role}.', 'success')
    return redirect(url_for('admin.panel'))


@admin_bp.route('/access/<int:user_id>', methods=['POST'])
@admin_required
def update_access(user_id):
    user = User.query.get_or_404(user_id)
    selected_channels = request.form.getlist('channels')

    # Clear existing access
    ChannelAccess.query.filter_by(user_id=user.id).delete()

    # Add new access
    for ch_id in selected_channels:
        db.session.add(ChannelAccess(user_id=user.id, channel_id=ch_id))

    db.session.commit()
    flash(f'Updated channel access for {user.email}.', 'success')
    return redirect(url_for('admin.panel'))


@admin_bp.route('/delete-user/<int:user_id>', methods=['POST'])
@admin_required
def delete_user(user_id):
    user = User.query.get_or_404(user_id)

    # Can't delete yourself
    if user.id == current_user.id:
        flash('Cannot delete your own account.', 'error')
        return redirect(url_for('admin.panel'))

    # Prevent deleting the last admin
    if user.is_admin:
        admin_count = User.query.filter_by(role='admin').count()
        if admin_count <= 1:
            flash('Cannot delete the last admin.', 'error')
            return redirect(url_for('admin.panel'))

    email = user.email
    db.session.delete(user)
    db.session.commit()
    flash(f'Deleted user {email}.', 'success')
    return redirect(url_for('admin.panel'))


@admin_bp.route('/reset-password/<int:user_id>', methods=['POST'])
@admin_required
def reset_password(user_id):
    user = User.query.get_or_404(user_id)
    temp_password = User.generate_temp_password()
    user.set_password(temp_password)
    user.must_change_password = True
    db.session.commit()
    flash(f'Reset password for {user.email}. New temporary password: {temp_password}', 'invite_success')
    return redirect(url_for('admin.panel'))
