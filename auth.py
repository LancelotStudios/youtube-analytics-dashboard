import re
from flask import Blueprint, render_template, redirect, url_for, request, flash
from flask_login import login_user, logout_user, login_required, current_user
from models import db, User

auth_bp = Blueprint('auth', __name__)


@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        if current_user.must_change_password:
            return redirect(url_for('auth.change_password'))
        return redirect(url_for('index'))

    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')

        user = User.query.filter_by(email=email).first()
        if user and user.check_password(password):
            login_user(user, remember=True)
            if user.must_change_password:
                return redirect(url_for('auth.change_password'))
            next_page = request.args.get('next')
            return redirect(next_page or url_for('index'))
        else:
            flash('Invalid email or password.', 'error')

    return render_template('auth_login.html')


@auth_bp.route('/change-password', methods=['GET', 'POST'])
@login_required
def change_password():
    if request.method == 'POST':
        password = request.form.get('password', '')
        confirm = request.form.get('confirm', '')

        # Validate password strength
        errors = []
        if len(password) < 16:
            errors.append('Password must be at least 16 characters.')
        if not re.search(r'[A-Z]', password):
            errors.append('Must contain at least one uppercase letter.')
        if not re.search(r'[a-z]', password):
            errors.append('Must contain at least one lowercase letter.')
        if not re.search(r'[0-9]', password):
            errors.append('Must contain at least one number.')
        if not re.search(r'[^A-Za-z0-9]', password):
            errors.append('Must contain at least one special character.')
        if password != confirm:
            errors.append('Passwords do not match.')

        if errors:
            for e in errors:
                flash(e, 'error')
        else:
            current_user.set_password(password)
            current_user.must_change_password = False
            db.session.commit()
            flash('Password updated successfully.', 'success')
            return redirect(url_for('index'))

    return render_template('change_password.html')


@auth_bp.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('auth.login'))
