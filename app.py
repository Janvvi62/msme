import os
import sqlite3
from datetime import date, datetime
from functools import wraps
from flask import Flask, g, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, 'msme_raksha.db')
app = Flask(__name__)
app.secret_key = os.environ.get('MSME_RAKSHA_SECRET', 'development-only-change-this-secret')
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax')


def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute('PRAGMA foreign_keys = ON')
    return g.db


@app.teardown_appcontext
def close_db(_error=None):
    db = g.pop('db', None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    db.executescript('''
    CREATE TABLE IF NOT EXISTS users (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      business_name TEXT NOT NULL,
      owner_name TEXT NOT NULL,
      email TEXT NOT NULL UNIQUE,
      phone TEXT,
      enterprise_type TEXT NOT NULL CHECK(enterprise_type IN ('Micro','Small')),
      password_hash TEXT NOT NULL,
      role TEXT NOT NULL DEFAULT 'business' CHECK(role IN ('business','admin')),
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS business_profiles (
      user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
      business_name TEXT NOT NULL DEFAULT '', owner_name TEXT NOT NULL DEFAULT '',
      business_type TEXT NOT NULL DEFAULT 'Micro Enterprise', udyam TEXT NOT NULL DEFAULT '',
      updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS document_checklist (
      user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      item_key TEXT NOT NULL, completed INTEGER NOT NULL DEFAULT 0 CHECK(completed IN (0,1)),
      updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
      PRIMARY KEY(user_id,item_key)
    );
    CREATE TABLE IF NOT EXISTS payment_reminders (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      invoice_id INTEGER NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
      reminder_type TEXT NOT NULL CHECK(reminder_type IN ('First','Second','Final')),
      method TEXT NOT NULL CHECK(method IN ('Email','Phone','WhatsApp','Letter','In person')),
      sent_on TEXT NOT NULL,
      message TEXT NOT NULL,
      buyer_response TEXT NOT NULL DEFAULT '',
      promised_date TEXT NOT NULL DEFAULT '',
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS invoices (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      buyer_name TEXT NOT NULL,
      invoice_number TEXT NOT NULL,
      amount REAL NOT NULL CHECK(amount > 0),
      issue_date TEXT NOT NULL,
      due_date TEXT NOT NULL,
      status TEXT NOT NULL DEFAULT 'Pending' CHECK(status IN ('Pending','Partially Paid','Paid')),
      amount_paid REAL NOT NULL DEFAULT 0 CHECK(amount_paid >= 0),
      notes TEXT DEFAULT '',
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
      UNIQUE(user_id, invoice_number)
    );
    ''')
    # Safe migration for databases created by earlier project versions.
    user_columns = [row['name'] for row in db.execute('PRAGMA table_info(users)').fetchall()]
    if 'role' not in user_columns:
        db.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'business'")
    db.commit()

with app.app_context():
    init_db()


def csrf_token():
    if 'csrf' not in session:
        session['csrf'] = os.urandom(24).hex()
    return session['csrf']


def csrf_valid():
    supplied = request.form.get('csrf') or request.headers.get('X-CSRF-Token')
    return supplied and supplied == session.get('csrf')

@app.before_request
def protect_mutations():
    if request.method in ('POST', 'PUT', 'PATCH', 'DELETE') and not csrf_valid():
        if request.path.startswith('/api/'):
            return jsonify(error='CSRF token missing or invalid'), 400
        return 'Security token invalid. Refresh and try again.', 400


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get('user_id'):
            if request.path.startswith('/api/'):
                return jsonify(error='Login required'), 401
            return redirect(url_for('login'))
        return fn(*args, **kwargs)
    return wrapper


def current_user():
    if not session.get('user_id'):
        return None
    return get_db().execute('SELECT id,business_name,owner_name,email,phone,enterprise_type,role FROM users WHERE id=?',
                            (session['user_id'],)).fetchone()

@app.context_processor
def inject_csrf():
    return {'csrf': csrf_token()}

@app.get('/')
def index():
    return redirect(url_for('app_home') if session.get('user_id') else url_for('login'))

@app.route('/register', methods=['GET','POST'])
def register():
    error = None
    if request.method == 'POST':
        business = request.form.get('business_name','').strip()
        owner = request.form.get('owner_name','').strip()
        email = request.form.get('email','').strip().lower()
        phone = request.form.get('phone','').strip()
        kind = request.form.get('enterprise_type','')
        password = request.form.get('password','')
        if not business or not owner or not email or kind not in ('Micro','Small') or len(password) < 8:
            error = 'Fill all required fields. Password must be at least 8 characters.'
        else:
            try:
                db = get_db()
                cur = db.execute('INSERT INTO users(business_name,owner_name,email,phone,enterprise_type,password_hash) VALUES(?,?,?,?,?,?)',
                    (business,owner,email,phone,kind,generate_password_hash(password)))
                db.commit()
                session.clear()
                session['user_id'] = cur.lastrowid
                csrf_token()
                return redirect(url_for('app_home'))
            except sqlite3.IntegrityError:
                error = 'This email is already registered.'
    return render_template('register.html', error=error)

@app.route('/login', methods=['GET','POST'])
def login():
    error = None
    if request.method == 'POST':
        email = request.form.get('email','').strip().lower()
        password = request.form.get('password','')
        user = get_db().execute('SELECT * FROM users WHERE email=?', (email,)).fetchone()
        if user and check_password_hash(user['password_hash'], password):
            session.clear()
            session['user_id'] = user['id']
            csrf_token()
            return redirect(url_for('admin_dashboard') if user['role'] == 'admin' else url_for('app_home'))
        error = 'Email or password is incorrect.'
    return render_template('login.html', error=error)

def admin_required(fn):
    @wraps(fn)
    @login_required
    def wrapper(*args, **kwargs):
        role = get_db().execute('SELECT role FROM users WHERE id=?', (session['user_id'],)).fetchone()
        if not role or role['role'] != 'admin':
            return 'Administrator access required.', 403
        return fn(*args, **kwargs)
    return wrapper


@app.get('/admin')
@admin_required
def admin_dashboard():
    db = get_db()
    stats = {
        'businesses': db.execute("SELECT COUNT(*) FROM users WHERE role='business'").fetchone()[0],
        'invoices': db.execute('SELECT COUNT(*) FROM invoices').fetchone()[0],
        'overdue': db.execute("SELECT COUNT(*) FROM invoices WHERE status!='Paid' AND due_date < ?", (date.today().isoformat(),)).fetchone()[0],
        'outstanding': db.execute('SELECT COALESCE(SUM(amount-amount_paid),0) FROM invoices').fetchone()[0]
    }
    # Only account metadata is shown; buyer names, invoice details and reminder messages remain private.
    accounts = db.execute("SELECT business_name,enterprise_type,created_at FROM users WHERE role='business' ORDER BY created_at DESC LIMIT 100").fetchall()
    return render_template('admin.html', stats=stats, accounts=accounts)


@app.cli.command('create-admin')
def create_admin():
    """Create or promote an administrator account from the terminal."""
    import getpass
    email = input('Admin email: ').strip().lower()
    password = getpass.getpass('Admin password (minimum 12 characters): ')
    if not email or len(password) < 12:
        print('A valid email and password of at least 12 characters are required.')
        return
    db = get_db()
    user = db.execute('SELECT id FROM users WHERE email=?', (email,)).fetchone()
    if user:
        db.execute("UPDATE users SET role='admin' WHERE id=?", (user['id'],))
    else:
        business = input('Admin organisation label: ').strip() or 'MSME Raksha Administration'
        owner = input('Administrator display name: ').strip() or 'Administrator'
        db.execute("INSERT INTO users(business_name,owner_name,email,enterprise_type,password_hash,role) VALUES(?,?,?,?,?,'admin')",
                   (business, owner, email, 'Micro', generate_password_hash(password)))
    db.commit()
    print('Administrator account created/updated. Sign in through the normal login page.')


@app.post('/logout')
@login_required
def logout():
    session.clear()
    return redirect(url_for('login'))

@app.get('/dashboard')
@login_required
def dashboard():
    return redirect(url_for('app_home'))

@app.get('/app')
@login_required
def app_home():
    return render_template('prototype.html', user=current_user())

@app.get('/api/me')
@login_required
def me():
    u = current_user()
    return jsonify(dict(u), csrf=csrf_token())

@app.get('/api/invoices')
@login_required
def list_invoices():
    rows = get_db().execute('SELECT * FROM invoices WHERE user_id=? ORDER BY due_date', (session['user_id'],)).fetchall()
    return jsonify([dict(r) for r in rows])

@app.post('/api/invoices')
@login_required
def add_invoice():
    data = request.get_json(silent=True) or {}
    fields = ['buyer_name','invoice_number','amount','issue_date','due_date']
    if any(not str(data.get(k,'')).strip() for k in fields):
        return jsonify(error='Required fields are missing'), 400
    try:
        amount = float(data['amount'])
        issue = date.fromisoformat(data['issue_date'])
        due = date.fromisoformat(data['due_date'])
        if amount <= 0 or due < issue:
            raise ValueError()
    except (ValueError, TypeError):
        return jsonify(error='Amount or dates are invalid'), 400
    try:
        initial_status = data.get('status', 'Pending')
        if initial_status not in ('Pending', 'Paid'):
            return jsonify(error='Status is invalid'), 400
        paid_amount = amount if initial_status == 'Paid' else 0
        db = get_db()
        cur = db.execute('INSERT INTO invoices(user_id,buyer_name,invoice_number,amount,issue_date,due_date,status,amount_paid,notes) VALUES(?,?,?,?,?,?,?,?,?)',
            (session['user_id'],data['buyer_name'].strip(),data['invoice_number'].strip(),amount,issue.isoformat(),due.isoformat(),initial_status,paid_amount,str(data.get('notes',''))[:1000]))
        db.commit()
        return jsonify(id=cur.lastrowid, message='Invoice added'), 201
    except sqlite3.IntegrityError:
        return jsonify(error='Invoice number already exists in your account'), 409

@app.patch('/api/invoices/<int:invoice_id>')
@login_required
def update_invoice(invoice_id):
    data = request.get_json(silent=True) or {}
    paid = data.get('amount_paid')
    status = data.get('status')
    if paid is None or status not in ('Pending','Partially Paid','Paid'):
        return jsonify(error='Provide amount_paid and a valid status'), 400
    try:
        paid = float(paid)
        row = get_db().execute('SELECT amount FROM invoices WHERE id=? AND user_id=?', (invoice_id,session['user_id'])).fetchone()
        if not row or paid < 0 or paid > row['amount']:
            return jsonify(error='Invoice not found or payment amount invalid'), 404
        if paid == row['amount']:
            status = 'Paid'
        elif paid > 0:
            status = 'Partially Paid'
        else:
            status = 'Pending'
        db=get_db(); db.execute('UPDATE invoices SET amount_paid=?,status=? WHERE id=? AND user_id=?',(paid,status,invoice_id,session['user_id'])); db.commit()
        return jsonify(message='Payment updated',status=status)
    except (ValueError,TypeError):
        return jsonify(error='Invalid payment amount'), 400


@app.post('/api/invoices/replace')
@login_required
def replace_invoices():
    data = request.get_json(silent=True) or {}
    items = data.get('invoices')
    if not isinstance(items, list) or len(items) > 500:
        return jsonify(error='Backup invoice list is invalid or too large (maximum 500).'), 400
    clean = []
    seen = set()
    try:
        for item in items:
            buyer = str(item.get('buyer', item.get('buyer_name', ''))).strip()
            number = str(item.get('number', item.get('invoice_number', ''))).strip()
            amount = float(item.get('amount'))
            issue = date.fromisoformat(str(item.get('date', item.get('issue_date', ''))))
            due = date.fromisoformat(str(item.get('due', item.get('due_date', ''))))
            status = item.get('status', 'Pending')
            if not buyer or not number or amount <= 0 or due < issue or status not in ('Pending','Paid') or number in seen:
                raise ValueError()
            seen.add(number)
            paid = amount if status == 'Paid' else 0
            notes = str(item.get('notes',''))[:1000]
            clean.append((buyer,number,amount,issue.isoformat(),due.isoformat(),status,paid,notes))
    except (ValueError, TypeError, AttributeError):
        return jsonify(error='Backup has invalid invoice data. No changes were made.'), 400
    db = get_db()
    try:
        db.execute('BEGIN')
        db.execute('DELETE FROM invoices WHERE user_id=?', (session['user_id'],))
        db.executemany('INSERT INTO invoices(user_id,buyer_name,invoice_number,amount,issue_date,due_date,status,amount_paid,notes) VALUES(?,?,?,?,?,?,?,?,?)',
            [(session['user_id'],*row) for row in clean])
        db.commit()
    except Exception:
        db.rollback()
        return jsonify(error='Could not restore backup. Existing invoices were retained.'), 400
    return jsonify(message='Invoices restored', count=len(clean))

@app.delete('/api/invoices/<int:invoice_id>')
@login_required
def delete_invoice(invoice_id):
    db=get_db(); cur=db.execute('DELETE FROM invoices WHERE id=? AND user_id=?',(invoice_id,session['user_id'])); db.commit()
    if cur.rowcount == 0:
        return jsonify(error='Invoice not found'), 404
    return jsonify(message='Invoice deleted')



@app.get('/api/profile')
@login_required
def get_profile():
    row = get_db().execute('SELECT business_name,owner_name,business_type,udyam FROM business_profiles WHERE user_id=?', (session['user_id'],)).fetchone()
    if row:
        return jsonify(dict(row))
    user = current_user()
    return jsonify(business_name=user['business_name'], owner_name=user['owner_name'], business_type=user['enterprise_type'] + ' Enterprise', udyam='')

@app.put('/api/profile')
@login_required
def save_profile():
    data = request.get_json(silent=True) or {}
    business = str(data.get('business_name','')).strip()
    owner = str(data.get('owner_name','')).strip()
    kind = str(data.get('business_type','')).strip()
    udyam = str(data.get('udyam','')).strip()
    if not business or not owner or kind not in ('Micro Enterprise','Small Enterprise','Medium Enterprise','Not sure'):
        return jsonify(error='Business name, owner name and a valid business type are required.'), 400
    if len(business)>150 or len(owner)>120 or len(udyam)>80:
        return jsonify(error='One or more fields exceed the allowed length.'), 400
    db=get_db()
    db.execute("""INSERT INTO business_profiles(user_id,business_name,owner_name,business_type,udyam,updated_at)
      VALUES(?,?,?,?,?,CURRENT_TIMESTAMP) ON CONFLICT(user_id) DO UPDATE SET
      business_name=excluded.business_name,owner_name=excluded.owner_name,business_type=excluded.business_type,
      udyam=excluded.udyam,updated_at=CURRENT_TIMESTAMP""", (session['user_id'],business,owner,kind,udyam))
    db.commit()
    return jsonify(message='Business profile saved')

@app.get('/api/checklist')
@login_required
def get_checklist():
    rows=get_db().execute('SELECT item_key,completed FROM document_checklist WHERE user_id=?',(session['user_id'],)).fetchall()
    return jsonify({r['item_key']:bool(r['completed']) for r in rows})

@app.put('/api/checklist')
@login_required
def save_checklist():
    data=request.get_json(silent=True) or {}
    if not isinstance(data,dict) or len(data)>30:
        return jsonify(error='Checklist data is invalid.'),400
    clean=[]
    for key,value in data.items():
        if not isinstance(key,str) or len(key)>40 or not isinstance(value,bool):
            return jsonify(error='Checklist item is invalid.'),400
        clean.append((session['user_id'],key,1 if value else 0))
    db=get_db(); db.execute('BEGIN')
    db.execute('DELETE FROM document_checklist WHERE user_id=?',(session['user_id'],))
    db.executemany('INSERT INTO document_checklist(user_id,item_key,completed) VALUES(?,?,?)',clean)
    db.commit()
    return jsonify(message='Checklist saved',count=len(clean))


@app.get('/api/reminders')
@login_required
def list_reminders():
    rows=get_db().execute("SELECT r.*,i.invoice_number,i.buyer_name FROM payment_reminders r JOIN invoices i ON i.id=r.invoice_id WHERE r.user_id=? ORDER BY r.sent_on DESC,r.id DESC",(session['user_id'],)).fetchall()
    return jsonify([dict(r) for r in rows])

@app.post('/api/reminders')
@login_required
def add_reminder():
    data=request.get_json(silent=True) or {}
    try:
        invoice_id=int(data.get('invoice_id'))
        reminder_type=str(data.get('reminder_type','')).strip()
        method=str(data.get('method','')).strip()
        sent_on=date.fromisoformat(str(data.get('sent_on',''))).isoformat()
        message=str(data.get('message','')).strip()
        promised=str(data.get('promised_date','')).strip()
        if promised: promised=date.fromisoformat(promised).isoformat()
        if reminder_type not in ('First','Second','Final') or method not in ('Email','Phone','WhatsApp','Letter','In person') or not message or len(message)>5000:
            raise ValueError()
    except (ValueError,TypeError):
        return jsonify(error='Check reminder type, method, dates and message (maximum 5,000 characters).'),400
    db=get_db()
    owned=db.execute('SELECT id FROM invoices WHERE id=? AND user_id=?',(invoice_id,session['user_id'])).fetchone()
    if not owned: return jsonify(error='Invoice not found in your account.'),404
    cur=db.execute("INSERT INTO payment_reminders(user_id,invoice_id,reminder_type,method,sent_on,message,buyer_response,promised_date) VALUES(?,?,?,?,?,?,?,?)",(session['user_id'],invoice_id,reminder_type,method,sent_on,message,str(data.get('buyer_response','')).strip()[:2000],promised))
    db.commit()
    return jsonify(id=cur.lastrowid,message='Reminder history saved'),201

@app.patch('/api/reminders/<int:reminder_id>')
@login_required
def update_reminder(reminder_id):
    data=request.get_json(silent=True) or {}
    response=str(data.get('buyer_response','')).strip()
    promised=str(data.get('promised_date','')).strip()
    try:
        if len(response)>2000: raise ValueError()
        if promised: promised=date.fromisoformat(promised).isoformat()
    except ValueError:
        return jsonify(error='Response is too long or promised date is invalid.'),400
    db=get_db(); cur=db.execute('UPDATE payment_reminders SET buyer_response=?,promised_date=? WHERE id=? AND user_id=?',(response,promised,reminder_id,session['user_id']))
    db.commit()
    if not cur.rowcount: return jsonify(error='Reminder not found.'),404
    return jsonify(message='Reminder response updated')

@app.delete('/api/reminders/<int:reminder_id>')
@login_required
def delete_reminder(reminder_id):
    db=get_db(); cur=db.execute('DELETE FROM payment_reminders WHERE id=? AND user_id=?',(reminder_id,session['user_id'])); db.commit()
    if not cur.rowcount: return jsonify(error='Reminder not found.'),404
    return jsonify(message='Reminder entry deleted')

if __name__ == '__main__':
    # Development only. Use a proper WSGI server and HTTPS for deployment.
    app.run(debug=True)
