from flask import Flask, render_template, request, redirect, url_for, session, jsonify, flash
import pandas as pd
import json
import os
from functools import wraps

app = Flask(__name__)
app.secret_key = 'cleena_secret_key_2026'

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, 'data')
CONFIG_FILE = os.path.join(BASE_DIR, 'db_config.json')

# ── Config helpers ────────────────────────────────────────────────────────────

def get_db_config():
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, 'r') as f:
            return json.load(f)
    return {}

def save_db_config(cfg):
    with open(CONFIG_FILE, 'w') as f:
        json.dump(cfg, f, indent=2)

def build_conn_str(cfg):
    db_type = cfg.get('db_type', '')
    host    = cfg.get('host', 'localhost')
    port    = cfg.get('port', '')
    db      = cfg.get('database', '')
    user    = cfg.get('username', '')
    pwd     = cfg.get('password', '')
    if db_type == 'mysql':
        p = port or '3306'
        return f"mysql+pymysql://{user}:{pwd}@{host}:{p}/{db}"
    elif db_type == 'postgresql':
        p = port or '5432'
        return f"postgresql+psycopg2://{user}:{pwd}@{host}:{p}/{db}"
    elif db_type == 'mssql':
        p = port or '1433'
        return f"mssql+pyodbc://{user}:{pwd}@{host}:{p}/{db}?driver=ODBC+Driver+17+for+SQL+Server"
    elif db_type == 'sqlite':
        return f"sqlite:///{db}"
    return None

def sql_read(query, cfg):
    from sqlalchemy import create_engine, text
    engine = create_engine(build_conn_str(cfg))
    with engine.connect() as conn:
        df = pd.read_sql(text(query), conn)
    engine.dispose()
    return df

def _post_process(df):
    """Apply same transforms as _read_tsv after SQL load."""
    df = df.dropna(subset=['ITEM_CODE'])
    if 'DOC_PKEY' in df.columns:
        df['DATE'] = pd.to_datetime(df['DOC_PKEY'].astype(str).str[:8], format='%Y%m%d', errors='coerce')
        df['DATE_STR'] = df['DATE'].dt.strftime('%Y-%m-%d')
    for col in ['QNTY', 'NET_WT', 'GROSS_WT', 'GSM', 'LENGTH', 'WIDTH']:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0)
    for col in ['ITEM_NAME','GRP_NAME','GRP_CODE','ITEM_CODE','GRADE','COLOR','AC_NAME1','SENT_SER']:
        if col in df.columns:
            df[col] = df[col].fillna('').astype(str).str.strip()
    return df

USERS = {
    'admin':      'cleena@2026',
    'production': 'prod@123',
    'store':      'store@123',
    'manager':    'manager@123',
}

# ── Data Loading ─────────────────────────────────────────────────────────────

def _read_tsv(path):
    df = pd.read_csv(path, sep='\t', encoding='utf-8')
    df = df.dropna(subset=['ITEM_CODE'])
    df['DATE'] = pd.to_datetime(df['DOC_PKEY'].str[:8], format='%Y%m%d', errors='coerce')
    df['DATE_STR'] = df['DATE'].dt.strftime('%Y-%m-%d')
    for col in ['QNTY', 'NET_WT', 'GROSS_WT', 'GSM', 'LENGTH', 'WIDTH']:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0)
    for col in ['ITEM_NAME','GRP_NAME','GRP_CODE','ITEM_CODE','GRADE','COLOR','AC_NAME1','SENT_SER']:
        if col in df.columns:
            df[col] = df[col].fillna('').astype(str).str.strip()
    return df


def load_mg_data():
    cfg = get_db_config()
    if cfg.get('enabled') and cfg.get('db_type'):
        t_all  = cfg.get('tbl_mg_complete', 'mg_complete')
        t_pend = cfg.get('tbl_mg_pending',  'mg_pending')
        all_mg  = _post_process(sql_read(f"SELECT * FROM {t_all}",  cfg))
        pending = _post_process(sql_read(f"SELECT * FROM {t_pend}", cfg))
    else:
        all_mg  = _read_tsv(os.path.join(DATA_DIR, 'mg_complete.XLS'))
        pending = _read_tsv(os.path.join(DATA_DIR, 'mg_pending.XLS'))

    pending_keys = set(pending['DOC_PKEY'])
    all_mg['IS_PENDING']    = all_mg['DOC_PKEY'].isin(pending_keys)
    all_mg['IS_DISPATCHED'] = ~all_mg['IS_PENDING']
    return all_mg, pending


def load_fg_data():
    cfg = get_db_config()
    if cfg.get('enabled') and cfg.get('db_type'):
        t_comp = cfg.get('tbl_fg_complete', 'fg_complete')
        t_pend = cfg.get('tbl_fg_pending',  'fg_pending')
        fg_comp = _post_process(sql_read(f"SELECT * FROM {t_comp}", cfg))
        fg_pend = _post_process(sql_read(f"SELECT * FROM {t_pend}", cfg))
    else:
        fg_comp = _read_tsv(os.path.join(DATA_DIR, 'fg_complete.XLS'))
        fg_pend = _read_tsv(os.path.join(DATA_DIR, 'fg_pending.XLS'))
    return fg_comp, fg_pend


def date_filter(df, date_from, date_to):
    if date_from:
        df = df[df['DATE'] >= pd.to_datetime(date_from, errors='coerce')]
    if date_to:
        df = df[df['DATE'] <= pd.to_datetime(date_to, errors='coerce')]
    return df


def r2(v):
    try:
        return round(float(v), 2)
    except Exception:
        return 0.0


# ── Auth ──────────────────────────────────────────────────────────────────────

def login_required(f):
    @wraps(f)
    def deco(*a, **kw):
        if 'user' not in session:
            return redirect(url_for('login'))
        return f(*a, **kw)
    return deco


# ── Routes ────────────────────────────────────────────────────────────────────

@app.route('/', methods=['GET', 'POST'])
def login():
    error = None
    if request.method == 'POST':
        u = request.form.get('username', '').strip().lower()
        p = request.form.get('password', '')
        if u in USERS and USERS[u] == p:
            session['user'] = u
            return redirect(url_for('dashboard'))
        error = 'Invalid username or password.'
    return render_template('login.html', error=error)


@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))


@app.route('/settings', methods=['GET', 'POST'])
@login_required
def settings():
    cfg = get_db_config()
    msg = None
    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'save':
            cfg = {
                'enabled':         request.form.get('enabled') == '1',
                'db_type':         request.form.get('db_type', ''),
                'host':            request.form.get('host', '').strip(),
                'port':            request.form.get('port', '').strip(),
                'database':        request.form.get('database', '').strip(),
                'username':        request.form.get('username', '').strip(),
                'password':        request.form.get('password', '').strip(),
                'tbl_mg_complete': request.form.get('tbl_mg_complete', 'mg_complete').strip(),
                'tbl_mg_pending':  request.form.get('tbl_mg_pending',  'mg_pending').strip(),
                'tbl_fg_complete': request.form.get('tbl_fg_complete', 'fg_complete').strip(),
                'tbl_fg_pending':  request.form.get('tbl_fg_pending',  'fg_pending').strip(),
            }
            save_db_config(cfg)
            msg = ('success', 'Settings saved successfully!')
        elif action == 'disable':
            cfg['enabled'] = False
            save_db_config(cfg)
            msg = ('info', 'SQL connection disabled. Using local TSV files.')
    return render_template('settings.html', cfg=cfg, msg=msg)


@app.route('/api/test-connection', methods=['POST'])
@login_required
def test_connection():
    data = request.get_json()
    try:
        from sqlalchemy import create_engine, text
        cfg_test = {
            'db_type':  data.get('db_type'),
            'host':     data.get('host'),
            'port':     data.get('port'),
            'database': data.get('database'),
            'username': data.get('username'),
            'password': data.get('password'),
        }
        conn_str = build_conn_str(cfg_test)
        if not conn_str:
            return jsonify({'ok': False, 'msg': 'Unknown DB type.'})
        engine = create_engine(conn_str, connect_args={'connect_timeout': 5})
        with engine.connect() as conn:
            conn.execute(text('SELECT 1'))
        engine.dispose()
        return jsonify({'ok': True, 'msg': 'Connection successful! Database is reachable.'})
    except Exception as e:
        return jsonify({'ok': False, 'msg': str(e)})


@app.route('/dashboard')
@login_required
def dashboard():
    mg_all, mg_pend = load_mg_data()
    fg_comp, fg_pend = load_fg_data()

    mg_dispatch = mg_all[mg_all['IS_DISPATCHED']]

    stats = {
        'mg_total_rolls':      len(mg_all),
        'mg_total_wt':         r2(mg_all['NET_WT'].sum()),
        'mg_pending_rolls':    len(mg_pend),
        'mg_pending_wt':       r2(mg_pend['NET_WT'].sum()),
        'mg_dispatched_rolls': len(mg_dispatch),
        'mg_dispatched_wt':    r2(mg_dispatch['NET_WT'].sum()),
        'fg_complete_rolls':   len(fg_comp),
        'fg_complete_wt':      r2(fg_comp['NET_WT'].sum()),
        'fg_pending_rolls':    len(fg_pend),
        'fg_pending_wt':       r2(fg_pend['NET_WT'].sum()),
        'mg_items':            mg_all['ITEM_CODE'].nunique(),
        'fg_items':            fg_comp['ITEM_CODE'].nunique(),
    }

    # Dispatch % from calender
    stats['dispatch_pct'] = r2(stats['mg_dispatched_wt'] / max(stats['mg_total_wt'], 1) * 100)

    # Daily MG production trend (NET_WT)
    mg_daily = mg_all.groupby('DATE_STR')['NET_WT'].sum().reset_index().sort_values('DATE_STR')
    fg_daily = fg_comp.groupby('DATE_STR')['NET_WT'].sum().reset_index().sort_values('DATE_STR')

    # Top 10 item groups by MG production weight
    mg_grp = mg_all.groupby('GRP_CODE')['NET_WT'].sum().nlargest(10).reset_index()

    # FG by machine/process (SENT_SER)
    fg_machine = fg_comp.groupby('SENT_SER')['NET_WT'].sum().nlargest(10).reset_index()

    chart_data = {
        'mg_daily_labels': mg_daily['DATE_STR'].tolist(),
        'mg_daily_data':   [r2(v) for v in mg_daily['NET_WT']],
        'fg_daily_labels': fg_daily['DATE_STR'].tolist(),
        'fg_daily_data':   [r2(v) for v in fg_daily['NET_WT']],
        'mg_grp_labels':   mg_grp['GRP_CODE'].tolist(),
        'mg_grp_data':     [r2(v) for v in mg_grp['NET_WT']],
        'fg_mach_labels':  fg_machine['SENT_SER'].tolist(),
        'fg_mach_data':    [r2(v) for v in fg_machine['NET_WT']],
    }

    return render_template('dashboard.html', stats=stats, chart_data=json.dumps(chart_data))


@app.route('/mg-report')
@login_required
def mg_report():
    date_from  = request.args.get('date_from', '')
    date_to    = request.args.get('date_to', '')
    grp_filter = request.args.get('grp', '')
    view_mode  = request.args.get('view', 'table')

    mg_all, mg_pend = load_mg_data()

    mg_all  = date_filter(mg_all,  date_from, date_to)
    mg_pend = date_filter(mg_pend, date_from, date_to)

    if grp_filter:
        mg_all  = mg_all[mg_all['GRP_CODE'] == grp_filter]
        mg_pend = mg_pend[mg_pend['GRP_CODE'] == grp_filter]

    mg_dispatch = mg_all[mg_all['IS_DISPATCHED']]
    pending_keys = set(mg_pend['DOC_PKEY'])

    grp_cols = ['ITEM_CODE', 'ITEM_NAME', 'GRP_CODE', 'GSM_RANGE', 'GRADE']

    prod_sum = mg_all.groupby(grp_cols, as_index=False).agg(
        TOTAL_ROLLS=('DOC_PKEY', 'count'),
        TOTAL_WT=('NET_WT', 'sum'),
        AVG_GSM=('GSM', 'mean'),
    )
    pend_sum = mg_pend.groupby(grp_cols, as_index=False).agg(
        PENDING_ROLLS=('DOC_PKEY', 'count'),
        PENDING_WT=('NET_WT', 'sum'),
    )
    disp_sum = mg_dispatch.groupby(grp_cols, as_index=False).agg(
        DISPATCHED_ROLLS=('DOC_PKEY', 'count'),
        DISPATCHED_WT=('NET_WT', 'sum'),
    )

    summary = prod_sum.merge(pend_sum, on=grp_cols, how='left') \
                      .merge(disp_sum, on=grp_cols, how='left')

    for c in ['PENDING_ROLLS','PENDING_WT','DISPATCHED_ROLLS','DISPATCHED_WT']:
        summary[c] = summary[c].fillna(0)

    summary['DISPATCH_PCT'] = (summary['DISPATCHED_WT'] / summary['TOTAL_WT'].replace(0,1) * 100).round(1)
    summary['AVG_GSM'] = summary['AVG_GSM'].round(2)
    summary = summary.sort_values('TOTAL_WT', ascending=False)
    for c in ['TOTAL_WT','PENDING_WT','DISPATCHED_WT']:
        summary[c] = summary[c].round(2)

    all_groups = sorted(mg_all['GRP_CODE'].replace('', pd.NA).dropna().unique())

    stats = {
        'total_rolls':      len(mg_all),
        'total_wt':         r2(mg_all['NET_WT'].sum()),
        'pending_rolls':    len(mg_pend),
        'pending_wt':       r2(mg_pend['NET_WT'].sum()),
        'dispatched_rolls': len(mg_dispatch),
        'dispatched_wt':    r2(mg_dispatch['NET_WT'].sum()),
        'unique_items':     summary['ITEM_CODE'].nunique(),
        'unique_groups':    summary['GRP_CODE'].nunique(),
        'dispatch_pct':     r2(mg_dispatch['NET_WT'].sum() / max(mg_all['NET_WT'].sum(),1) * 100),
    }

    top15 = summary.nlargest(15, 'TOTAL_WT')
    grp_pie = summary.groupby('GRP_CODE')[['TOTAL_WT','PENDING_WT','DISPATCHED_WT']].sum().reset_index()

    chart_data = {
        'bar_labels':    top15['ITEM_NAME'].str[:35].tolist(),
        'bar_pending':   top15['PENDING_WT'].tolist(),
        'bar_dispatch':  top15['DISPATCHED_WT'].tolist(),
        'pie_labels':    grp_pie['GRP_CODE'].tolist(),
        'pie_pending':   grp_pie['PENDING_WT'].tolist(),
        'pie_dispatch':  grp_pie['DISPATCHED_WT'].tolist(),
    }

    rows = summary.to_dict(orient='records')

    return render_template('mg_report.html',
        stats=stats, rows=rows, chart_data=json.dumps(chart_data),
        all_groups=all_groups, date_from=date_from, date_to=date_to,
        grp_filter=grp_filter, view_mode=view_mode,
    )


@app.route('/fg-report')
@login_required
def fg_report():
    date_from  = request.args.get('date_from', '')
    date_to    = request.args.get('date_to', '')
    grp_filter = request.args.get('grp', '')
    view_mode  = request.args.get('view', 'table')

    fg_comp, fg_pend = load_fg_data()

    fg_comp = date_filter(fg_comp, date_from, date_to)
    fg_pend = date_filter(fg_pend, date_from, date_to)

    if grp_filter:
        fg_comp = fg_comp[fg_comp['GRP_CODE'] == grp_filter]
        fg_pend = fg_pend[fg_pend['GRP_CODE'] == grp_filter]

    grp_cols = ['ITEM_CODE', 'ITEM_NAME', 'GRP_CODE', 'GSM_RANGE']

    comp_sum = fg_comp.groupby(grp_cols, as_index=False).agg(
        FG_COMP_ROLLS=('DOC_PKEY', 'count'),
        FG_COMP_WT=('NET_WT', 'sum'),
        AVG_GSM=('GSM', 'mean'),
    )
    pend_sum = fg_pend.groupby(grp_cols, as_index=False).agg(
        FG_PEND_ROLLS=('DOC_PKEY', 'count'),
        FG_PEND_WT=('NET_WT', 'sum'),
    )

    summary = comp_sum.merge(pend_sum, on=grp_cols, how='left')
    summary[['FG_PEND_ROLLS','FG_PEND_WT']] = summary[['FG_PEND_ROLLS','FG_PEND_WT']].fillna(0)
    summary['TOTAL_ROLLS'] = summary['FG_COMP_ROLLS'] + summary['FG_PEND_ROLLS']
    summary['TOTAL_WT']    = (summary['FG_COMP_WT'] + summary['FG_PEND_WT']).round(2)
    summary['COMP_PCT']    = (summary['FG_COMP_WT'] / summary['TOTAL_WT'].replace(0,1) * 100).round(1)
    summary['AVG_GSM']     = summary['AVG_GSM'].round(2)
    summary = summary.sort_values('TOTAL_WT', ascending=False)
    for c in ['FG_COMP_WT','FG_PEND_WT']:
        summary[c] = summary[c].round(2)

    all_groups = sorted(fg_comp['GRP_CODE'].replace('', pd.NA).dropna().unique())

    stats = {
        'fg_comp_rolls':  len(fg_comp),
        'fg_comp_wt':     r2(fg_comp['NET_WT'].sum()),
        'fg_pend_rolls':  len(fg_pend),
        'fg_pend_wt':     r2(fg_pend['NET_WT'].sum()),
        'total_wt':       r2(fg_comp['NET_WT'].sum() + fg_pend['NET_WT'].sum()),
        'unique_items':   summary['ITEM_CODE'].nunique(),
        'unique_groups':  summary['GRP_CODE'].nunique(),
        'comp_pct':       r2(fg_comp['NET_WT'].sum() / max(fg_comp['NET_WT'].sum() + fg_pend['NET_WT'].sum(), 1) * 100),
    }

    top15   = summary.nlargest(15, 'TOTAL_WT')
    grp_pie = summary.groupby('GRP_CODE')[['FG_COMP_WT','FG_PEND_WT']].sum().reset_index()

    # Top customers
    cust = fg_comp.groupby('AC_NAME1')['NET_WT'].sum().reset_index()
    cust = cust[cust['AC_NAME1'] != ''].nlargest(10, 'NET_WT')

    # Machine/Process breakdown
    mach = fg_comp.groupby('SENT_SER')['NET_WT'].sum().reset_index()
    mach = mach[mach['SENT_SER'] != ''].nlargest(10, 'NET_WT')

    chart_data = {
        'bar_labels':   top15['ITEM_NAME'].str[:35].tolist(),
        'bar_comp':     top15['FG_COMP_WT'].tolist(),
        'bar_pend':     top15['FG_PEND_WT'].tolist(),
        'pie_labels':   grp_pie['GRP_CODE'].tolist(),
        'pie_comp':     grp_pie['FG_COMP_WT'].tolist(),
        'pie_pend':     grp_pie['FG_PEND_WT'].tolist(),
        'cust_labels':  cust['AC_NAME1'].str[:30].tolist(),
        'cust_data':    [r2(v) for v in cust['NET_WT']],
        'mach_labels':  mach['SENT_SER'].tolist(),
        'mach_data':    [r2(v) for v in mach['NET_WT']],
    }

    rows = summary.to_dict(orient='records')

    return render_template('fg_report.html',
        stats=stats, rows=rows, chart_data=json.dumps(chart_data),
        all_groups=all_groups, date_from=date_from, date_to=date_to,
        grp_filter=grp_filter, view_mode=view_mode,
    )


@app.route('/item-analysis')
@login_required
def item_analysis():
    item_code = request.args.get('item', '')
    date_from = request.args.get('date_from', '')
    date_to   = request.args.get('date_to', '')

    mg_all, mg_pend = load_mg_data()
    fg_comp, fg_pend = load_fg_data()

    all_items = pd.concat([
        mg_all[['ITEM_CODE','ITEM_NAME','GRP_CODE']],
        fg_comp[['ITEM_CODE','ITEM_NAME','GRP_CODE']]
    ]).drop_duplicates('ITEM_CODE').sort_values('ITEM_NAME')

    detail = None
    chart_data = {}

    if item_code:
        mg_f    = date_filter(mg_all[mg_all['ITEM_CODE'] == item_code], date_from, date_to)
        mgp_f   = date_filter(mg_pend[mg_pend['ITEM_CODE'] == item_code], date_from, date_to)
        fgc_f   = date_filter(fg_comp[fg_comp['ITEM_CODE'] == item_code], date_from, date_to)
        fgp_f   = date_filter(fg_pend[fg_pend['ITEM_CODE'] == item_code], date_from, date_to)

        mg_disp = mg_f[mg_f['IS_DISPATCHED']]

        name = mg_f['ITEM_NAME'].iloc[0] if len(mg_f) > 0 else (fgc_f['ITEM_NAME'].iloc[0] if len(fgc_f) > 0 else item_code)
        grp  = mg_f['GRP_CODE'].iloc[0]  if len(mg_f) > 0 else ''
        gsm  = mg_f['GSM_RANGE'].iloc[0] if len(mg_f) > 0 else ''

        detail = {
            'item_code': item_code, 'item_name': name, 'grp': grp, 'gsm_range': gsm,
            # MG metrics (use NET_WT as primary)
            'mg_total_rolls':    len(mg_f),
            'mg_total_wt':       r2(mg_f['NET_WT'].sum()),
            'mg_pending_rolls':  len(mgp_f),
            'mg_pending_wt':     r2(mgp_f['NET_WT'].sum()),
            'mg_dispatch_rolls': len(mg_disp),
            'mg_dispatch_wt':    r2(mg_disp['NET_WT'].sum()),
            # FG metrics
            'fg_comp_rolls': len(fgc_f),
            'fg_comp_wt':    r2(fgc_f['NET_WT'].sum()),
            'fg_pend_rolls': len(fgp_f),
            'fg_pend_wt':    r2(fgp_f['NET_WT'].sum()),
            # Grade breakdown
            'grade': mg_f['GRADE'].iloc[0] if len(mg_f) > 0 else '',
            'avg_gsm': r2(mg_f['GSM'].mean()) if len(mg_f) > 0 else 0,
        }
        total_mg = detail['mg_total_wt']
        detail['pending_pct']  = r2(detail['mg_pending_wt']  / max(total_mg,1) * 100)
        detail['dispatch_pct'] = r2(detail['mg_dispatch_wt'] / max(total_mg,1) * 100)
        detail['fg_pct']       = r2(detail['fg_comp_wt']     / max(total_mg,1) * 100)

        mg_daily  = mg_f.groupby('DATE_STR')['NET_WT'].sum().reset_index().sort_values('DATE_STR')
        fgc_daily = fgc_f.groupby('DATE_STR')['NET_WT'].sum().reset_index().sort_values('DATE_STR')
        grade_grp = mg_f.groupby('GRADE')['NET_WT'].sum().reset_index()
        grade_grp = grade_grp[grade_grp['GRADE'] != '']

        chart_data = {
            'mg_daily_labels': mg_daily['DATE_STR'].tolist(),
            'mg_daily_data':   [r2(v) for v in mg_daily['NET_WT']],
            'fg_daily_labels': fgc_daily['DATE_STR'].tolist(),
            'fg_daily_data':   [r2(v) for v in fgc_daily['NET_WT']],
            'grade_labels':    grade_grp['GRADE'].tolist(),
            'grade_data':      [r2(v) for v in grade_grp['NET_WT']],
            'summary_labels':  ['MG Produced','MG Pending','MG Dispatched','FG Complete','FG Pending'],
            'summary_data':    [
                detail['mg_total_wt'], detail['mg_pending_wt'],
                detail['mg_dispatch_wt'], detail['fg_comp_wt'], detail['fg_pend_wt'],
            ],
        }

    return render_template('item_analysis.html',
        all_items=all_items.to_dict(orient='records'),
        detail=detail, chart_data=json.dumps(chart_data),
        selected=item_code, date_from=date_from, date_to=date_to,
    )


@app.route('/api/kpi')
@login_required
def api_kpi():
    mg_all, mg_pend = load_mg_data()
    fg_comp, fg_pend = load_fg_data()
    return jsonify({
        'mg_produced_wt':   r2(mg_all['NET_WT'].sum()),
        'mg_pending_wt':    r2(mg_pend['NET_WT'].sum()),
        'mg_dispatch_wt':   r2(mg_all[mg_all['IS_DISPATCHED']]['NET_WT'].sum()),
        'fg_complete_wt':   r2(fg_comp['NET_WT'].sum()),
        'fg_pending_wt':    r2(fg_pend['NET_WT'].sum()),
    })


@app.route('/product-status')
@login_required
def product_status():
    date_from  = request.args.get('date_from', '')
    date_to    = request.args.get('date_to', '')
    search     = request.args.get('q', '').strip().upper()
    grp_filter = request.args.get('grp', '')

    mg_all, mg_pend = load_mg_data()
    fg_comp, fg_pend = load_fg_data()

    mg_all  = date_filter(mg_all,  date_from, date_to)
    mg_pend = date_filter(mg_pend, date_from, date_to)
    fg_comp = date_filter(fg_comp, date_from, date_to)
    fg_pend = date_filter(fg_pend, date_from, date_to)

    if grp_filter:
        mg_all  = mg_all[mg_all['GRP_CODE']  == grp_filter]
        mg_pend = mg_pend[mg_pend['GRP_CODE'] == grp_filter]
        fg_comp = fg_comp[fg_comp['GRP_CODE'] == grp_filter]
        fg_pend = fg_pend[fg_pend['GRP_CODE'] == grp_filter]

    # ── MG item-wise summary ──────────────────────────────────────
    mg_grp_cols = ['ITEM_CODE', 'ITEM_NAME', 'GRP_CODE', 'GSM_RANGE', 'GRADE']

    mg_sum = mg_all.groupby(mg_grp_cols, as_index=False).agg(
        total_rolls=('DOC_PKEY', 'count'),
        total_wt=('NET_WT', 'sum'),
        first_date=('DATE', 'min'),
        last_date=('DATE', 'max'),
    )
    pend_sum = mg_pend.groupby(mg_grp_cols, as_index=False).agg(
        pend_rolls=('DOC_PKEY', 'count'),
        pend_wt=('NET_WT', 'sum'),
    )
    mg_items = mg_sum.merge(pend_sum, on=mg_grp_cols, how='left')
    mg_items[['pend_rolls','pend_wt']] = mg_items[['pend_rolls','pend_wt']].fillna(0)
    mg_items['disp_rolls'] = mg_items['total_rolls'] - mg_items['pend_rolls']
    mg_items['disp_wt']    = (mg_items['total_wt']   - mg_items['pend_wt']).clip(lower=0)
    mg_items['disp_pct']   = (mg_items['disp_wt'] / mg_items['total_wt'].replace(0,1) * 100).round(1)

    for c in ['total_wt','pend_wt','disp_wt']:
        mg_items[c] = mg_items[c].round(2)

    mg_items['first_date'] = mg_items['first_date'].dt.strftime('%d %b')
    mg_items['last_date']  = mg_items['last_date'].dt.strftime('%d %b')

    def mg_status(r):
        if r.disp_pct == 100:     return 'ALL_DISPATCHED'
        elif r.disp_pct > 0:      return 'DISPATCHING'
        else:                     return 'PENDING'

    mg_items['STATUS'] = mg_items.apply(mg_status, axis=1)

    # ── FG item-wise summary ─────────────────────────────────────
    fg_grp_cols = ['ITEM_CODE', 'ITEM_NAME', 'GRP_CODE', 'GSM_RANGE']

    fg_comp_s = fg_comp.groupby(fg_grp_cols, as_index=False).agg(
        fg_comp_rolls=('DOC_PKEY', 'count'),
        fg_comp_wt=('NET_WT', 'sum'),
        avg_gsm=('GSM', 'mean'),
        first_date=('DATE', 'min'),
        last_date=('DATE', 'max'),
    )
    fg_pend_s = fg_pend.groupby(fg_grp_cols, as_index=False).agg(
        fg_pend_rolls=('DOC_PKEY', 'count'),
        fg_pend_wt=('NET_WT', 'sum'),
    )
    fg_items = fg_comp_s.merge(fg_pend_s, on=fg_grp_cols, how='left')
    fg_items[['fg_pend_rolls','fg_pend_wt']] = fg_items[['fg_pend_rolls','fg_pend_wt']].fillna(0)
    fg_items['total_wt']   = (fg_items['fg_comp_wt'] + fg_items['fg_pend_wt']).round(2)
    fg_items['comp_pct']   = (fg_items['fg_comp_wt'] / fg_items['total_wt'].replace(0,1) * 100).round(1)
    fg_items['avg_gsm']    = fg_items['avg_gsm'].round(2)
    fg_items['fg_comp_wt'] = fg_items['fg_comp_wt'].round(2)
    fg_items['fg_pend_wt'] = fg_items['fg_pend_wt'].round(2)
    fg_items['first_date'] = fg_items['first_date'].dt.strftime('%d %b')
    fg_items['last_date']  = fg_items['last_date'].dt.strftime('%d %b')

    def fg_status(r):
        if r.fg_pend_wt == 0:   return 'FG_COMPLETE'
        elif r.fg_comp_wt > 0:  return 'FG_PARTIAL'
        else:                   return 'FG_PENDING'

    fg_items['STATUS'] = fg_items.apply(fg_status, axis=1)

    # ── Search filter ─────────────────────────────────────────────
    if search:
        mg_items = mg_items[
            mg_items['ITEM_CODE'].str.upper().str.contains(search, na=False) |
            mg_items['ITEM_NAME'].str.upper().str.contains(search, na=False) |
            mg_items['GRP_CODE'].str.upper().str.contains(search, na=False)
        ]
        fg_items = fg_items[
            fg_items['ITEM_CODE'].str.upper().str.contains(search, na=False) |
            fg_items['ITEM_NAME'].str.upper().str.contains(search, na=False) |
            fg_items['GRP_CODE'].str.upper().str.contains(search, na=False)
        ]

    # ── Daily totals for bar chart ────────────────────────────────
    mg_daily = mg_all.groupby('DATE_STR')['NET_WT'].sum().reset_index().sort_values('DATE_STR')
    fg_daily = fg_comp.groupby('DATE_STR')['NET_WT'].sum().reset_index().sort_values('DATE_STR')

    # ── All groups for filter ─────────────────────────────────────
    all_groups = sorted(set(
        mg_all['GRP_CODE'].replace('', pd.NA).dropna().unique().tolist() +
        fg_comp['GRP_CODE'].replace('', pd.NA).dropna().unique().tolist()
    ))

    stats = {
        'mg_total':      len(mg_items),
        'mg_pending':    (mg_items['STATUS'] == 'PENDING').sum(),
        'mg_dispatching':(mg_items['STATUS'] == 'DISPATCHING').sum(),
        'mg_all_disp':   (mg_items['STATUS'] == 'ALL_DISPATCHED').sum(),
        'fg_total':      len(fg_items),
        'fg_complete':   (fg_items['STATUS'] == 'FG_COMPLETE').sum(),
        'fg_partial':    (fg_items['STATUS'] == 'FG_PARTIAL').sum(),
        'fg_pending_only':(fg_items['STATUS'] == 'FG_PENDING').sum(),
    }

    chart_data = {
        'mg_labels': mg_daily['DATE_STR'].tolist(),
        'mg_data':   [r2(v) for v in mg_daily['NET_WT']],
        'fg_labels': fg_daily['DATE_STR'].tolist(),
        'fg_data':   [r2(v) for v in fg_daily['NET_WT']],
    }

    return render_template('product_status.html',
        mg_items=mg_items.to_dict(orient='records'),
        fg_items=fg_items.to_dict(orient='records'),
        stats=stats,
        chart_data=json.dumps(chart_data),
        all_groups=all_groups,
        date_from=date_from, date_to=date_to,
        search=search, grp_filter=grp_filter,
    )


@app.route('/summary-report')
@login_required
def summary_report():
    date_from  = request.args.get('date_from', '')
    date_to    = request.args.get('date_to', '')
    grp_filter = request.args.get('grp', '')

    mg_all, mg_pend = load_mg_data()
    fg_comp, fg_pend = load_fg_data()

    mg_all  = date_filter(mg_all,  date_from, date_to)
    mg_pend = date_filter(mg_pend, date_from, date_to)
    fg_comp = date_filter(fg_comp, date_from, date_to)
    fg_pend = date_filter(fg_pend, date_from, date_to)

    if grp_filter:
        mg_all  = mg_all[mg_all['GRP_CODE']   == grp_filter]
        mg_pend = mg_pend[mg_pend['GRP_CODE'] == grp_filter]
        fg_comp = fg_comp[fg_comp['GRP_CODE'] == grp_filter]
        fg_pend = fg_pend[fg_pend['GRP_CODE'] == grp_filter]

    mg_dispatch = mg_all[mg_all['IS_DISPATCHED']]

    # ── Top-line KPIs ──────────────────────────────────────────────
    total_mg_wt      = r2(mg_all['NET_WT'].sum())
    total_mg_rolls   = len(mg_all)
    pending_mg_wt    = r2(mg_pend['NET_WT'].sum())
    pending_mg_rolls = len(mg_pend)
    dispatch_mg_wt   = r2(mg_dispatch['NET_WT'].sum())
    dispatch_mg_rolls= len(mg_dispatch)
    dispatch_pct     = r2(dispatch_mg_wt / max(total_mg_wt, 1) * 100)

    fg_comp_wt   = r2(fg_comp['NET_WT'].sum())
    fg_comp_rolls= len(fg_comp)
    fg_pend_wt   = r2(fg_pend['NET_WT'].sum())
    fg_pend_rolls= len(fg_pend)
    fg_total_wt  = r2(fg_comp_wt + fg_pend_wt)
    fg_comp_pct  = r2(fg_comp_wt / max(fg_total_wt, 1) * 100)

    # ── Group-wise MG summary ───────────────────────────────────────
    grp_cols = ['GRP_CODE']
    mg_grp = mg_all.groupby(grp_cols, as_index=False).agg(
        total_rolls=('DOC_PKEY','count'), total_wt=('NET_WT','sum'),
        unique_items=('ITEM_CODE','nunique'),
    )
    pend_grp = mg_pend.groupby(grp_cols, as_index=False).agg(
        pend_rolls=('DOC_PKEY','count'), pend_wt=('NET_WT','sum'),
    )
    disp_grp = mg_dispatch.groupby(grp_cols, as_index=False).agg(
        disp_rolls=('DOC_PKEY','count'), disp_wt=('NET_WT','sum'),
    )
    mg_grp_sum = mg_grp.merge(pend_grp, on='GRP_CODE', how='left') \
                       .merge(disp_grp, on='GRP_CODE', how='left')
    for c in ['pend_rolls','pend_wt','disp_rolls','disp_wt']:
        mg_grp_sum[c] = mg_grp_sum[c].fillna(0)
    mg_grp_sum['disp_pct'] = (mg_grp_sum['disp_wt'] / mg_grp_sum['total_wt'].replace(0,1) * 100).round(1)
    for c in ['total_wt','pend_wt','disp_wt']:
        mg_grp_sum[c] = mg_grp_sum[c].round(2)
    mg_grp_sum = mg_grp_sum.sort_values('total_wt', ascending=False)

    # ── Top 20 MG items by weight ──────────────────────────────────
    item_cols = ['ITEM_CODE','ITEM_NAME','GRP_CODE','GSM_RANGE','GRADE']
    mg_item = mg_all.groupby(item_cols, as_index=False).agg(
        total_rolls=('DOC_PKEY','count'), total_wt=('NET_WT','sum'), avg_gsm=('GSM','mean'),
    )
    pend_item = mg_pend.groupby(item_cols, as_index=False).agg(
        pend_wt=('NET_WT','sum'), pend_rolls=('DOC_PKEY','count'),
    )
    disp_item = mg_dispatch.groupby(item_cols, as_index=False).agg(
        disp_wt=('NET_WT','sum'), disp_rolls=('DOC_PKEY','count'),
    )
    mg_items = mg_item.merge(pend_item, on=item_cols, how='left') \
                      .merge(disp_item, on=item_cols, how='left')
    for c in ['pend_wt','pend_rolls','disp_wt','disp_rolls']:
        mg_items[c] = mg_items[c].fillna(0)
    mg_items['disp_pct'] = (mg_items['disp_wt'] / mg_items['total_wt'].replace(0,1) * 100).round(1)
    mg_items['avg_gsm']  = mg_items['avg_gsm'].round(1)
    for c in ['total_wt','pend_wt','disp_wt']:
        mg_items[c] = mg_items[c].round(2)

    def mg_status(r):
        if r['disp_pct'] == 100:  return 'ALL_DISPATCHED'
        elif r['disp_pct'] > 0:   return 'DISPATCHING'
        else:                     return 'PENDING'
    mg_items['status'] = mg_items.apply(mg_status, axis=1)
    mg_items = mg_items.sort_values('total_wt', ascending=False)

    # ── Top 20 FG items by weight ──────────────────────────────────
    fg_cols = ['ITEM_CODE','ITEM_NAME','GRP_CODE','GSM_RANGE']
    fg_comp_s = fg_comp.groupby(fg_cols, as_index=False).agg(
        fg_comp_rolls=('DOC_PKEY','count'), fg_comp_wt=('NET_WT','sum'), avg_gsm=('GSM','mean'),
    )
    fg_pend_s = fg_pend.groupby(fg_cols, as_index=False).agg(
        fg_pend_rolls=('DOC_PKEY','count'), fg_pend_wt=('NET_WT','sum'),
    )
    fg_items = fg_comp_s.merge(fg_pend_s, on=fg_cols, how='left')
    for c in ['fg_pend_rolls','fg_pend_wt']:
        fg_items[c] = fg_items[c].fillna(0)
    fg_items['total_wt']  = (fg_items['fg_comp_wt'] + fg_items['fg_pend_wt']).round(2)
    fg_items['comp_pct']  = (fg_items['fg_comp_wt'] / fg_items['total_wt'].replace(0,1) * 100).round(1)
    fg_items['avg_gsm']   = fg_items['avg_gsm'].round(1)
    fg_items['fg_comp_wt']= fg_items['fg_comp_wt'].round(2)
    fg_items['fg_pend_wt']= fg_items['fg_pend_wt'].round(2)

    def fg_status(r):
        if r['fg_pend_wt'] == 0:   return 'FG_COMPLETE'
        elif r['fg_comp_wt'] > 0:  return 'FG_PARTIAL'
        else:                      return 'FG_PENDING'
    fg_items['status'] = fg_items.apply(fg_status, axis=1)
    fg_items = fg_items.sort_values('total_wt', ascending=False)

    # ── Daily trend ─────────────────────────────────────────────────
    mg_daily = mg_all.groupby('DATE_STR')['NET_WT'].sum().reset_index().sort_values('DATE_STR')
    fg_daily = fg_comp.groupby('DATE_STR')['NET_WT'].sum().reset_index().sort_values('DATE_STR')

    # ── Grade breakdown ──────────────────────────────────────────────
    grade_mg = mg_all.groupby('GRADE')['NET_WT'].sum().reset_index()
    grade_mg = grade_mg[grade_mg['GRADE'] != ''].sort_values('NET_WT', ascending=False)

    # ── Customer analysis (FG) ───────────────────────────────────────
    cust = fg_comp.groupby('AC_NAME1').agg(
        rolls=('DOC_PKEY','count'), wt=('NET_WT','sum')
    ).reset_index()
    cust = cust[cust['AC_NAME1'] != ''].sort_values('wt', ascending=False).head(15)
    cust['wt'] = cust['wt'].round(2)

    all_groups = sorted(set(
        mg_all['GRP_CODE'].replace('', pd.NA).dropna().unique().tolist() +
        fg_comp['GRP_CODE'].replace('', pd.NA).dropna().unique().tolist()
    ))

    stats = {
        'total_mg_wt': total_mg_wt,       'total_mg_rolls': total_mg_rolls,
        'pending_mg_wt': pending_mg_wt,   'pending_mg_rolls': pending_mg_rolls,
        'dispatch_mg_wt': dispatch_mg_wt, 'dispatch_mg_rolls': dispatch_mg_rolls,
        'dispatch_pct': dispatch_pct,
        'fg_comp_wt': fg_comp_wt,         'fg_comp_rolls': fg_comp_rolls,
        'fg_pend_wt': fg_pend_wt,         'fg_pend_rolls': fg_pend_rolls,
        'fg_total_wt': fg_total_wt,       'fg_comp_pct': fg_comp_pct,
        'mg_unique_items': mg_all['ITEM_CODE'].nunique(),
        'fg_unique_items': fg_comp['ITEM_CODE'].nunique(),
        'mg_groups': mg_all['GRP_CODE'].nunique(),
        # status counts
        'mg_all_dispatched': (mg_items['status'] == 'ALL_DISPATCHED').sum(),
        'mg_dispatching':    (mg_items['status'] == 'DISPATCHING').sum(),
        'mg_pending_only':   (mg_items['status'] == 'PENDING').sum(),
        'fg_complete_items': (fg_items['status'] == 'FG_COMPLETE').sum(),
        'fg_partial_items':  (fg_items['status'] == 'FG_PARTIAL').sum(),
        'fg_pending_items':  (fg_items['status'] == 'FG_PENDING').sum(),
    }

    chart_data = {
        'mg_daily_labels': mg_daily['DATE_STR'].tolist(),
        'mg_daily_data':   [r2(v) for v in mg_daily['NET_WT']],
        'fg_daily_labels': fg_daily['DATE_STR'].tolist(),
        'fg_daily_data':   [r2(v) for v in fg_daily['NET_WT']],
        'grp_labels':      mg_grp_sum['GRP_CODE'].tolist(),
        'grp_total':       [r2(v) for v in mg_grp_sum['total_wt']],
        'grp_pend':        [r2(v) for v in mg_grp_sum['pend_wt']],
        'grp_disp':        [r2(v) for v in mg_grp_sum['disp_wt']],
        'grade_labels':    grade_mg['GRADE'].tolist(),
        'grade_data':      [r2(v) for v in grade_mg['NET_WT']],
        'cust_labels':     cust['AC_NAME1'].str[:30].tolist(),
        'cust_data':       cust['wt'].tolist(),
        'stage_labels':    ['MG Total','MG Pending','MG Dispatched','FG Complete','FG Pending'],
        'stage_data':      [total_mg_wt, pending_mg_wt, dispatch_mg_wt, fg_comp_wt, fg_pend_wt],
    }

    return render_template('summary_report.html',
        stats=stats,
        mg_grp_rows=mg_grp_sum.to_dict(orient='records'),
        mg_item_rows=mg_items.to_dict(orient='records'),
        fg_item_rows=fg_items.to_dict(orient='records'),
        cust_rows=cust.to_dict(orient='records'),
        chart_data=json.dumps(chart_data),
        all_groups=all_groups,
        date_from=date_from, date_to=date_to, grp_filter=grp_filter,
    )


if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=6009)
