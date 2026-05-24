import os, json, sqlite3, re
from datetime import datetime, date, timedelta
from pathlib import Path
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify
from werkzeug.utils import secure_filename
from bazi import calculate_bazi
from wuyunliuqi import analyze_wuyunliuqi, combined_analysis
from herb_data import HERBS, CATEGORIES, check_herb_conflicts
from classical_formulas import CLASSICAL_FORMULAS

app = Flask(__name__)
app.secret_key = 'tcm-clinic-secret-key-2024'
BASE_DIR = Path(__file__).resolve().parent
UPLOAD_FOLDER = BASE_DIR / 'static' / 'uploads'
DB_PATH = BASE_DIR / 'clinic.db'
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'bmp', 'webp'}
UPLOAD_FOLDER.mkdir(parents=True, exist_ok=True)
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024

def allowed_file(f): return '.' in f and f.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS
def get_db():
    conn = sqlite3.connect(str(DB_PATH)); conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL"); conn.execute("PRAGMA foreign_keys=ON")
    return conn

@app.template_filter('parse_json')
def parse_json_filter(s):
    try: return json.loads(s)
    except: return []

def init_db():
    conn = get_db()
    conn.executescript('''
        CREATE TABLE IF NOT EXISTS families (id INTEGER PRIMARY KEY AUTOINCREMENT, family_name TEXT NOT NULL, contact_phone TEXT DEFAULT '', subscription_expiry TEXT DEFAULT '', notes TEXT DEFAULT '', created_at TEXT DEFAULT (datetime('now','localtime')));
        CREATE TABLE IF NOT EXISTS patients (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, gender TEXT DEFAULT '', age INTEGER, phone TEXT DEFAULT '', address TEXT DEFAULT '', notes TEXT DEFAULT '', birth_date TEXT DEFAULT '', birth_time TEXT DEFAULT '', family_id INTEGER, created_at TEXT DEFAULT (datetime('now','localtime')), FOREIGN KEY (family_id) REFERENCES families(id) ON DELETE SET NULL);
        CREATE TABLE IF NOT EXISTS visits (id INTEGER PRIMARY KEY AUTOINCREMENT, patient_id INTEGER NOT NULL, visit_date TEXT NOT NULL, chief_complaint TEXT DEFAULT '', diagnosis TEXT DEFAULT '', notes TEXT DEFAULT '', is_follow_up INTEGER DEFAULT 0, created_at TEXT DEFAULT (datetime('now','localtime')), FOREIGN KEY (patient_id) REFERENCES patients(id) ON DELETE CASCADE);
        CREATE TABLE IF NOT EXISTS visit_photos (id INTEGER PRIMARY KEY AUTOINCREMENT, visit_id INTEGER NOT NULL, photo_path TEXT NOT NULL, photo_type TEXT DEFAULT 'tongue', created_at TEXT DEFAULT (datetime('now','localtime')), FOREIGN KEY (visit_id) REFERENCES visits(id) ON DELETE CASCADE);
        CREATE TABLE IF NOT EXISTS prescriptions (id INTEGER PRIMARY KEY AUTOINCREMENT, visit_id INTEGER NOT NULL UNIQUE, herbs TEXT DEFAULT '[]', instructions TEXT DEFAULT '', days INTEGER DEFAULT 7, created_at TEXT DEFAULT (datetime('now','localtime')), FOREIGN KEY (visit_id) REFERENCES visits(id) ON DELETE CASCADE);
        CREATE TABLE IF NOT EXISTS herb_library (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, pinyin TEXT DEFAULT '', nature TEXT DEFAULT '', taste TEXT DEFAULT '', meridians TEXT DEFAULT '', min_dosage REAL DEFAULT 3, max_dosage REAL DEFAULT 15, effects TEXT DEFAULT '', category TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS prescription_templates (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, herbs TEXT DEFAULT '[]', instructions TEXT DEFAULT '', days INTEGER DEFAULT 7, category TEXT DEFAULT '自创', source TEXT DEFAULT '', description TEXT DEFAULT '', created_at TEXT DEFAULT (datetime('now','localtime')));
        CREATE TABLE IF NOT EXISTS tags (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, color TEXT DEFAULT '#8B4513');
        CREATE TABLE IF NOT EXISTS visit_tags (id INTEGER PRIMARY KEY AUTOINCREMENT, visit_id INTEGER NOT NULL, tag_id INTEGER NOT NULL, FOREIGN KEY (visit_id) REFERENCES visits(id) ON DELETE CASCADE, FOREIGN KEY (tag_id) REFERENCES tags(id) ON DELETE CASCADE, UNIQUE(visit_id, tag_id));
    ''')
    for col, col_def in [('birth_date',"TEXT DEFAULT ''"),('birth_time',"TEXT DEFAULT ''"),('is_follow_up','INTEGER DEFAULT 0'),('category',"TEXT DEFAULT ''")]:
        try: conn.execute(f'SELECT {col} FROM patients' if col in ('birth_date','birth_time') else f'SELECT {col} FROM visits' if col=='is_follow_up' else f'SELECT {col} FROM herb_library')
        except sqlite3.OperationalError:
            tbl = 'patients' if col in ('birth_date','birth_time') else ('visits' if col=='is_follow_up' else 'herb_library')
            conn.execute(f'ALTER TABLE {tbl} ADD COLUMN {col} {col_def}')
    count = conn.execute('SELECT COUNT(*) as c FROM herb_library').fetchone()['c']
    if count == 0:
        for h in HERBS:
            conn.execute('INSERT INTO herb_library (name,pinyin,taste,nature,meridians,min_dosage,max_dosage,effects,category) VALUES (?,?,?,?,?,?,?,?,?)',
                         (h[0],h[1],h[2],h[3],h[4],h[5],h[6],h[7],h[8] if len(h)>8 else ''))
    tc = conn.execute('SELECT COUNT(*) as c FROM tags').fetchone()['c']
    if tc == 0:
        for t,c in [('脾胃','#b9770e'),('失眠','#7d3c98'),('肝郁','#1a56db'),('湿气','#17a589'),('气虚','#717d7e'),('血虚','#c0392b'),('阴虚','#d35400'),('阳虚','#2c3e50'),('疼痛','#e74c3c'),('咳嗽','#2980b9'),('皮肤','#f39c12'),('妇科','#e91e90')]:
            conn.execute('INSERT INTO tags (name,color) VALUES (?,?)', (t,c))
    # Migrate template columns
    for col, col_def in [('category',"TEXT DEFAULT '自创'"),('source',"TEXT DEFAULT ''"),('description',"TEXT DEFAULT ''")]:
        try: conn.execute(f'SELECT {col} FROM prescription_templates LIMIT 1')
        except sqlite3.OperationalError: conn.execute(f'ALTER TABLE prescription_templates ADD COLUMN {col} {col_def}')
    # Seed classical formulas
    tc2 = conn.execute("SELECT COUNT(*) as c FROM prescription_templates WHERE category='经典'").fetchone()['c']
    if tc2 == 0:
        for name, source, cat, herbs, instructions, days, desc in CLASSICAL_FORMULAS:
            conn.execute('INSERT INTO prescription_templates (name,herbs,instructions,days,category,source,description) VALUES (?,?,?,?,?,?,?)',
                         (name, json.dumps(herbs, ensure_ascii=False), instructions, days, '经典', source, desc))
    conn.commit(); conn.close()

# ---- Helpers ----
def get_subscription_alerts():
    conn = get_db(); today = date.today().isoformat(); soon = (date.today()+timedelta(days=7)).isoformat()
    families = conn.execute("SELECT f.*,(SELECT COUNT(*) FROM patients WHERE family_id=f.id) as member_count FROM families f WHERE f.subscription_expiry != '' AND f.subscription_expiry <= ? ORDER BY f.subscription_expiry ASC",(soon,)).fetchall(); conn.close()
    alerts = []
    for f in families:
        try: exp = datetime.strptime(f['subscription_expiry'],'%Y-%m-%d').date(); days = (exp-date.today()).days
        except ValueError: days = 0
        alerts.append({'id':f['id'],'family_name':f['family_name'],'contact_phone':f['contact_phone'] or '','expiry':f['subscription_expiry'],'alert_type':'expired' if days<0 else 'soon','days':days,'member_count':f['member_count']})
    return alerts

def get_all_families():
    conn = get_db(); families = conn.execute("SELECT f.*,(SELECT COUNT(*) FROM patients WHERE family_id=f.id) as member_count FROM families f ORDER BY f.subscription_expiry ASC").fetchall(); conn.close()
    result = []
    for f in families:
        fd = dict(f)
        if fd['subscription_expiry']:
            try: exp = datetime.strptime(fd['subscription_expiry'],'%Y-%m-%d').date(); fd['days_left'] = (exp-date.today()).days
            except ValueError: fd['days_left'] = None
            if fd['days_left'] is not None: fd['status'] = 'expired' if fd['days_left']<0 else ('soon' if fd['days_left']<=7 else ('ok' if fd['days_left']<=30 else 'good'))
        else: fd['days_left']=None; fd['status']='no_expiry'
        result.append(fd)
    return result

# ---- Dashboard ----
@app.route('/')
def index():
    alerts = get_subscription_alerts()
    expired_count = sum(1 for a in alerts if a['alert_type']=='expired')
    soon_count = sum(1 for a in alerts if a['alert_type']=='soon')
    conn = get_db()
    recent = conn.execute("SELECT p.*,f.family_name,(SELECT COUNT(*) FROM visits WHERE patient_id=p.id) as visit_count FROM patients p LEFT JOIN families f ON p.family_id=f.id ORDER BY p.created_at DESC LIMIT 10").fetchall(); conn.close()
    return render_template('index.html',alerts=alerts,expired_count=expired_count,soon_count=soon_count,recent_patients=recent,hide_nav=True)

# ---- Families ----
@app.route('/families')
def family_list(): return render_template('families.html',families=get_all_families())

@app.route('/family/add',methods=['POST'])
def family_add():
    d=request.form; conn=get_db()
    conn.execute('INSERT INTO families (family_name,contact_phone,subscription_expiry,notes) VALUES (?,?,?,?)',(d['family_name'],d.get('contact_phone',''),d.get('subscription_expiry',''),d.get('notes',''))); conn.commit(); conn.close()
    flash('宗门添加成功','success'); return redirect(url_for('family_list'))

@app.route('/family/<int:family_id>')
def family_detail(family_id):
    conn=get_db()
    family=conn.execute('SELECT * FROM families WHERE id=?',(family_id,)).fetchone()
    if not family: conn.close(); flash('宗门不存在','error'); return redirect(url_for('family_list'))
    members=conn.execute("SELECT p.*,(SELECT COUNT(*) FROM visits WHERE patient_id=p.id) as visit_count FROM patients p WHERE p.family_id=? ORDER BY p.name",(family_id,)).fetchall()
    unassigned=conn.execute("SELECT * FROM patients WHERE family_id IS NULL OR family_id=0 ORDER BY name").fetchall(); conn.close()
    fd=dict(family)
    if fd['subscription_expiry']:
        try: exp=datetime.strptime(fd['subscription_expiry'],'%Y-%m-%d').date(); fd['days_left']=(exp-date.today()).days
        except ValueError: fd['days_left']=None
        if fd['days_left'] is not None: fd['status']='expired' if fd['days_left']<0 else ('soon' if fd['days_left']<=7 else ('ok' if fd['days_left']<=30 else 'good'))
    else: fd['days_left']=None; fd['status']='no_expiry'
    return render_template('family_detail.html',family=fd,members=members,unassigned=unassigned)

@app.route('/family/<int:family_id>/edit',methods=['POST'])
def family_edit(family_id):
    d=request.form; conn=get_db()
    conn.execute('UPDATE families SET family_name=?,contact_phone=?,subscription_expiry=?,notes=? WHERE id=?',(d['family_name'],d.get('contact_phone',''),d.get('subscription_expiry',''),d.get('notes',''),family_id)); conn.commit(); conn.close()
    flash('宗门信息已更新','success'); return redirect(url_for('family_detail',family_id=family_id))

@app.route('/family/<int:family_id>/renew',methods=['POST'])
def family_renew(family_id):
    conn=get_db(); family=conn.execute('SELECT subscription_expiry FROM families WHERE id=?',(family_id,)).fetchone()
    try: new_date=datetime.strptime(family['subscription_expiry'],'%Y-%m-%d').date().replace(year=datetime.strptime(family['subscription_expiry'],'%Y-%m-%d').date().year+1) if family and family['subscription_expiry'] else date.today().replace(year=date.today().year+1)
    except: new_date=date.today().replace(year=date.today().year+1)
    conn.execute('UPDATE families SET subscription_expiry=? WHERE id=?',(new_date.isoformat(),family_id)); conn.commit(); conn.close()
    flash(f'已续费至 {new_date.isoformat()}','success'); return redirect(request.referrer or url_for('family_detail',family_id=family_id))

@app.route('/family/<int:family_id>/add-member',methods=['POST'])
def family_add_member(family_id):
    conn=get_db(); conn.execute('UPDATE patients SET family_id=? WHERE id=?',(family_id,request.form['patient_id'])); conn.commit(); conn.close()
    flash('成员已添加','success'); return redirect(url_for('family_detail',family_id=family_id))

@app.route('/family/<int:family_id>/remove-member/<int:patient_id>',methods=['POST'])
def family_remove_member(family_id,patient_id):
    conn=get_db(); conn.execute('UPDATE patients SET family_id=NULL WHERE id=? AND family_id=?',(patient_id,family_id)); conn.commit(); conn.close()
    flash('成员已移出','success'); return redirect(url_for('family_detail',family_id=family_id))

@app.route('/family/<int:family_id>/delete',methods=['POST'])
def family_delete(family_id):
    conn=get_db(); conn.execute('UPDATE patients SET family_id=NULL WHERE family_id=?',(family_id,)); conn.execute('DELETE FROM families WHERE id=?',(family_id,)); conn.commit(); conn.close()
    flash('宗门已删除','success'); return redirect(url_for('family_list'))

# ---- Patients ----
@app.route('/patients')
def patient_list():
    conn=get_db(); patients=conn.execute("SELECT p.*,f.family_name,(SELECT COUNT(*) FROM visits WHERE patient_id=p.id) as visit_count FROM patients p LEFT JOIN families f ON p.family_id=f.id ORDER BY p.created_at DESC").fetchall()
    families=conn.execute('SELECT id,family_name FROM families ORDER BY family_name').fetchall(); conn.close()
    return render_template('patients.html',patients=patients,all_families=families)

@app.route('/patient/add',methods=['POST'])
def patient_add():
    d=request.form; fid=d.get('family_id','') or None; conn=get_db()
    cursor=conn.execute('INSERT INTO patients (name,gender,age,phone,address,notes,family_id,birth_date,birth_time) VALUES (?,?,?,?,?,?,?,?,?)',(d['name'],d.get('gender',''),d.get('age',0),d.get('phone',''),d.get('address',''),d.get('notes',''),fid,d.get('birth_date',''),d.get('birth_time','')))
    pid=cursor.lastrowid; conn.commit(); conn.close(); flash('修仙者添加成功','success'); return redirect(url_for('patient_detail',patient_id=pid))

@app.route('/patient/<int:patient_id>/edit',methods=['POST'])
def patient_edit(patient_id):
    d=request.form; fid=d.get('family_id','') or None; conn=get_db()
    conn.execute('UPDATE patients SET name=?,gender=?,age=?,phone=?,address=?,notes=?,family_id=?,birth_date=?,birth_time=? WHERE id=?',(d['name'],d.get('gender',''),d.get('age',0),d.get('phone',''),d.get('address',''),d.get('notes',''),fid,d.get('birth_date',''),d.get('birth_time',''),patient_id)); conn.commit(); conn.close()
    flash('修仙者信息已更新','success'); return redirect(url_for('patient_detail',patient_id=patient_id))

@app.route('/patient/<int:patient_id>/delete',methods=['POST'])
def patient_delete(patient_id):
    conn=get_db()
    photos=conn.execute('SELECT vp.photo_path FROM visit_photos vp JOIN visits v ON vp.visit_id=v.id WHERE v.patient_id=?',(patient_id,)).fetchall()
    for p in photos:
        fp=UPLOAD_FOLDER/p['photo_path']
        if fp.exists(): fp.unlink()
    conn.execute('DELETE FROM patients WHERE id=?',(patient_id,)); conn.commit(); conn.close(); flash('已删除','success'); return redirect(url_for('patient_list'))

@app.route('/patient/<int:patient_id>')
def patient_detail(patient_id):
    conn=get_db()
    patient=conn.execute("SELECT p.*,f.family_name,f.subscription_expiry as family_expiry FROM patients p LEFT JOIN families f ON p.family_id=f.id WHERE p.id=?",(patient_id,)).fetchone()
    if not patient: conn.close(); flash('修仙者不存在','error'); return redirect(url_for('patient_list'))
    visits=conn.execute("SELECT v.*,p2.herbs,p2.instructions,p2.days,(SELECT GROUP_CONCAT(photo_path) FROM visit_photos WHERE visit_id=v.id) as photos FROM visits v LEFT JOIN prescriptions p2 ON v.id=p2.visit_id WHERE v.patient_id=? ORDER BY v.visit_date DESC",(patient_id,)).fetchall()
    visits_list=[]
    prev_complaint=None; prev_diagnosis=None; prev_photos=[]
    for v in visits:
        vd=dict(v); vd['photos']=vd['photos'].split(',') if vd['photos'] else []
        vd['herbs']=json.loads(vd['herbs']) if vd['herbs'] else []
        tags=conn.execute("SELECT t.name,t.color FROM tags t JOIN visit_tags vt ON t.id=vt.tag_id WHERE vt.visit_id=?",(v['id'],)).fetchall()
        vd['tags']=[{'name':t['name'],'color':t['color']} for t in tags]
        if vd.get('is_follow_up') and prev_complaint:
            vd['prev_complaint']=prev_complaint; vd['prev_diagnosis']=prev_diagnosis
            vd['prev_photos']=prev_photos
        prev_complaint=vd.get('chief_complaint',''); prev_diagnosis=vd.get('diagnosis',''); prev_photos=vd['photos']
        visits_list.append(vd)
    all_families=conn.execute('SELECT id,family_name FROM families ORDER BY family_name').fetchall()
    all_tags=conn.execute('SELECT * FROM tags ORDER BY name').fetchall()
    templates=conn.execute('SELECT * FROM prescription_templates ORDER BY name').fetchall()
    conn.close()
    bazi_data=None; wuyun_data=None; combo=None
    if patient['birth_date']:
        try:
            bazi_data=calculate_bazi(patient['birth_date'],patient['birth_time'] or '12:00')
            wuyun_data=analyze_wuyunliuqi(int(patient['birth_date'][:4]),int(patient['birth_date'][5:7]) if len(patient['birth_date'])>=7 else None)
            combo=combined_analysis(bazi_data,wuyun_data)
        except: pass
    return render_template('patient_detail.html',patient=patient,visits=visits_list,all_families=all_families,bazi=bazi_data,wuyun=wuyun_data,combo=combo,all_tags=all_tags,templates=templates)

@app.route('/patient/<int:patient_id>/bazi')
def patient_bazi(patient_id):
    conn=get_db(); patient=conn.execute('SELECT * FROM patients WHERE id=?',(patient_id,)).fetchone(); conn.close()
    if not patient or not patient['birth_date']: return jsonify({'error':'未设置出生日期'}),400
    bazi=calculate_bazi(patient['birth_date'],patient['birth_time'] or '12:00')
    wuyun=analyze_wuyunliuqi(int(patient['birth_date'][:4]),int(patient['birth_date'][5:7]) if len(patient['birth_date'])>=7 else None)
    return jsonify({'bazi':bazi,'wuyunliuqi':wuyun,'combined':combined_analysis(bazi,wuyun)})

@app.route('/patient/<int:patient_id>/photos')
def patient_photos(patient_id):
    conn=get_db()
    visits=conn.execute("SELECT v.id,v.visit_date,v.chief_complaint,vp.photo_path FROM visits v JOIN visit_photos vp ON v.id=vp.visit_id WHERE v.patient_id=? ORDER BY v.visit_date DESC",(patient_id,)).fetchall(); conn.close()
    result={}
    for v in visits:
        k=f"{v['visit_date']} #{v['id']}"
        if k not in result: result[k]={'date':v['visit_date'],'complaint':v['chief_complaint'] or '','photos':[]}
        result[k]['photos'].append(v['photo_path'])
    return jsonify(list(result.values()))

# ---- Visits ----
@app.route('/patient/<int:patient_id>/visit/add',methods=['POST'])
def visit_add(patient_id):
    d=request.form; conn=get_db()
    cursor=conn.execute('INSERT INTO visits (patient_id,visit_date,chief_complaint,diagnosis,notes,is_follow_up) VALUES (?,?,?,?,?,?)',(patient_id,d.get('visit_date',date.today().isoformat()),d.get('chief_complaint',''),d.get('diagnosis',''),d.get('visit_notes',''),int(d.get('is_follow_up',0))))
    visit_id=cursor.lastrowid
    conn.execute('INSERT INTO prescriptions (visit_id,herbs,instructions,days) VALUES (?,?,?,?)',(visit_id,d.get('herbs','[]'),d.get('instructions',''),int(d.get('days',7))))
    for photo in (request.files.getlist('photos') or []):
        if photo and photo.filename and allowed_file(photo.filename):
            fn=f"{visit_id}_{datetime.now().strftime('%Y%m%d%H%M%S')}_{secure_filename(photo.filename)}"
            photo.save(str(UPLOAD_FOLDER/fn)); conn.execute('INSERT INTO visit_photos (visit_id,photo_path,photo_type) VALUES (?,?,?)',(visit_id,fn,'tongue'))
    for tid in request.form.getlist('tags'): conn.execute('INSERT OR IGNORE INTO visit_tags (visit_id,tag_id) VALUES (?,?)',(visit_id,int(tid)))
    conn.commit(); conn.close(); flash('就诊记录添加成功','success'); return redirect(url_for('patient_detail',patient_id=patient_id))

@app.route('/visit/<int:visit_id>/edit',methods=['POST'])
def visit_edit(visit_id):
    d=request.form; conn=get_db()
    visit=conn.execute('SELECT patient_id FROM visits WHERE id=?',(visit_id,)).fetchone()
    if not visit: conn.close(); flash('就诊记录不存在','error'); return redirect(url_for('index'))
    conn.execute('UPDATE visits SET visit_date=?,chief_complaint=?,diagnosis=?,notes=?,is_follow_up=? WHERE id=?',(d.get('visit_date',date.today().isoformat()),d.get('chief_complaint',''),d.get('diagnosis',''),d.get('visit_notes',''),int(d.get('is_follow_up',0)),visit_id))
    e=conn.execute('SELECT id FROM prescriptions WHERE visit_id=?',(visit_id,)).fetchone()
    if e: conn.execute('UPDATE prescriptions SET herbs=?,instructions=?,days=? WHERE visit_id=?',(d.get('herbs','[]'),d.get('instructions',''),int(d.get('days',7)),visit_id))
    else: conn.execute('INSERT INTO prescriptions (visit_id,herbs,instructions,days) VALUES (?,?,?,?)',(visit_id,d.get('herbs','[]'),d.get('instructions',''),int(d.get('days',7))))
    for photo in (request.files.getlist('photos') or []):
        if photo and photo.filename and allowed_file(photo.filename):
            fn=f"{visit_id}_{datetime.now().strftime('%Y%m%d%H%M%S')}_{secure_filename(photo.filename)}"
            photo.save(str(UPLOAD_FOLDER/fn)); conn.execute('INSERT INTO visit_photos (visit_id,photo_path,photo_type) VALUES (?,?,?)',(visit_id,fn,'tongue'))
    conn.execute('DELETE FROM visit_tags WHERE visit_id=?',(visit_id,))
    for tid in request.form.getlist('tags'): conn.execute('INSERT OR IGNORE INTO visit_tags (visit_id,tag_id) VALUES (?,?)',(visit_id,int(tid)))
    conn.commit(); conn.close(); flash('就诊记录已更新','success'); return redirect(url_for('patient_detail',patient_id=visit['patient_id']))

@app.route('/visit/<int:visit_id>/delete',methods=['POST'])
def visit_delete(visit_id):
    conn=get_db(); visit=conn.execute('SELECT patient_id FROM visits WHERE id=?',(visit_id,)).fetchone()
    photos=conn.execute('SELECT photo_path FROM visit_photos WHERE visit_id=?',(visit_id,)).fetchall()
    for p in photos:
        fp=UPLOAD_FOLDER/p['photo_path']
        if fp.exists(): fp.unlink()
    conn.execute('DELETE FROM visits WHERE id=?',(visit_id,)); conn.commit(); conn.close()
    flash('就诊记录已删除','success'); return redirect(url_for('patient_detail',patient_id=visit['patient_id']))

@app.route('/visit/<int:visit_id>/photo/<path:filename>/delete',methods=['POST'])
def photo_delete(visit_id,filename):
    fp=UPLOAD_FOLDER/filename
    if fp.exists(): fp.unlink()
    conn=get_db(); conn.execute('DELETE FROM visit_photos WHERE visit_id=? AND photo_path=?',(visit_id,filename)); conn.commit(); conn.close()
    return jsonify({'status':'ok'})

# ---- PDF ----
@app.route('/visit/<int:visit_id>/print')
def visit_print(visit_id):
    conn=get_db()
    visit=conn.execute("SELECT v.*,p2.herbs,p2.instructions,p2.days,pt.name as patient_name,pt.gender,pt.age,pt.phone FROM visits v JOIN patients pt ON v.patient_id=pt.id LEFT JOIN prescriptions p2 ON v.id=p2.visit_id WHERE v.id=?",(visit_id,)).fetchone()
    if not visit: conn.close(); return 'Not found',404
    photos=conn.execute('SELECT photo_path FROM visit_photos WHERE visit_id=?',(visit_id,)).fetchall(); conn.close()
    return render_template('print.html',visit=visit,herbs=json.loads(visit['herbs']) if visit['herbs'] else [],photos=[p['photo_path'] for p in photos])

# ---- Templates ----
@app.route('/templates')
def template_list():
    conn=get_db()
    classic=conn.execute("SELECT * FROM prescription_templates WHERE category='经典' ORDER BY source, name").fetchall()
    custom=conn.execute("SELECT * FROM prescription_templates WHERE category!='经典' ORDER BY name").fetchall()
    conn.close()
    return render_template('templates.html',classic_templates=classic,custom_templates=custom)

@app.route('/template/add',methods=['POST'])
def template_add():
    d=request.form; conn=get_db()
    conn.execute('INSERT INTO prescription_templates (name,herbs,instructions,days) VALUES (?,?,?,?)',(d['name'],d.get('herbs','[]'),d.get('instructions',''),int(d.get('days',7)))); conn.commit(); conn.close()
    flash('丹方添加成功','success'); return redirect(url_for('template_list'))

@app.route('/template/<int:tid>/edit',methods=['POST'])
def template_edit(tid):
    d=request.form; conn=get_db()
    conn.execute('UPDATE prescription_templates SET name=?,herbs=?,instructions=?,days=? WHERE id=?',(d['name'],d.get('herbs','[]'),d.get('instructions',''),int(d.get('days',7)),tid)); conn.commit(); conn.close()
    flash('丹方已更新','success'); return redirect(url_for('template_list'))

@app.route('/template/<int:tid>/delete',methods=['POST'])
def template_delete(tid):
    conn=get_db(); conn.execute('DELETE FROM prescription_templates WHERE id=?',(tid,)); conn.commit(); conn.close()
    flash('丹方已删除','success'); return redirect(url_for('template_list'))

@app.route('/template/<int:tid>/json')
def template_json(tid):
    conn=get_db(); t=conn.execute('SELECT * FROM prescription_templates WHERE id=?',(tid,)).fetchone(); conn.close()
    if not t: return jsonify({}),404
    return jsonify({'name':t['name'],'herbs':json.loads(t['herbs']),'instructions':t['instructions'],'days':t['days'],'source':t['source'] or '','description':t['description'] or '','category':t['category'] or '自创'})

# ---- Herb API ----
@app.route('/api/herbs')
def api_herbs():
    q=request.args.get('q','').strip(); cat=request.args.get('cat','').strip()
    conn=get_db()
    sql="SELECT * FROM herb_library"; params=[]
    conditions=[]
    if q: conditions.append("(name LIKE ? OR pinyin LIKE ?)"); params.extend([f'%{q}%',f'%{q}%'])
    if cat: conditions.append("category=?"); params.append(cat)
    if conditions: sql+=" WHERE "+" AND ".join(conditions)
    sql+=" ORDER BY name LIMIT 50"
    herbs=conn.execute(sql,params).fetchall(); conn.close()
    return jsonify([dict(h) for h in herbs])

@app.route('/api/herbs/check_conflicts',methods=['POST'])
def api_check_conflicts():
    herbs=request.json.get('herbs',[]) if request.is_json else []
    warnings=check_herb_conflicts(herbs)
    return jsonify({'warnings':warnings,'safe':len(warnings)==0})

@app.route('/herbs')
def herb_page():
    conn=get_db(); herbs=conn.execute('SELECT * FROM herb_library ORDER BY category, name').fetchall(); conn.close()
    return render_template('herbs.html',herbs=herbs,categories=CATEGORIES)

# ---- Tags ----
@app.route('/api/tags')
def api_tags():
    conn=get_db(); tags=conn.execute('SELECT * FROM tags ORDER BY name').fetchall(); conn.close()
    return jsonify([dict(t) for t in tags])

@app.route('/tag/add',methods=['POST'])
def tag_add():
    d=request.form; conn=get_db()
    try: conn.execute('INSERT INTO tags (name,color) VALUES (?,?)',(d['name'],d.get('color','#8B4513'))); conn.commit()
    except sqlite3.IntegrityError: pass
    conn.close(); flash('标签已添加','success'); return redirect(request.referrer or '/')

# ---- Statistics ----
@app.route('/stats')
def stats_page():
    conn=get_db()
    # Top herbs
    top_herbs=conn.execute("SELECT herbs FROM prescriptions").fetchall()
    herb_count={}
    for r in top_herbs:
        try:
            for h in json.loads(r['herbs']): herb_count[h['name']]=herb_count.get(h['name'],0)+1
        except: pass
    top_herbs_list=sorted(herb_count.items(),key=lambda x:x[1],reverse=True)[:20]

    # Diagnosis frequency
    diag=conn.execute("SELECT diagnosis FROM visits WHERE diagnosis != ''").fetchall()
    diag_count={}
    for r in diag:
        d=r['diagnosis']
        if d: diag_count[d]=diag_count.get(d,0)+1
    top_diag=sorted(diag_count.items(),key=lambda x:x[1],reverse=True)[:10]

    # Tag usage
    tag_usage=conn.execute("SELECT t.name,t.color,COUNT(*) as cnt FROM tags t JOIN visit_tags vt ON t.id=vt.tag_id GROUP BY t.id ORDER BY cnt DESC").fetchall()

    # Visit stats
    total_patients=conn.execute("SELECT COUNT(*) as c FROM patients").fetchone()['c']
    total_visits=conn.execute("SELECT COUNT(*) as c FROM visits").fetchone()['c']
    total_families=conn.execute("SELECT COUNT(*) as c FROM families").fetchone()['c']

    # Monthly visit trend (last 6 months)
    months=[]
    for i in range(5,-1,-1):
        m=(date.today().replace(day=1)-timedelta(days=i*30)).strftime('%Y-%m')
        c=conn.execute("SELECT COUNT(*) as cnt FROM visits WHERE visit_date LIKE ?",(f'{m}%',)).fetchone()['cnt']
        months.append({'month':m,'count':c})

    # Most active patients
    active=conn.execute("SELECT p.name,COUNT(*) as cnt FROM visits v JOIN patients p ON v.patient_id=p.id GROUP BY v.patient_id ORDER BY cnt DESC LIMIT 10").fetchall()

    conn.close()
    return render_template('stats.html',top_herbs=top_herbs_list,top_diag=top_diag,tag_usage=[dict(t) for t in tag_usage],total_patients=total_patients,total_visits=total_visits,total_families=total_families,months=months,active_patients=[dict(a) for a in active])

if __name__ == '__main__':
    init_db()
    port = int(os.environ.get('PORT', 5000))
    debug = os.environ.get('FLASK_DEBUG', '0') == '1'
    print('\n火灮阁 已启动'); print(f'访问地址: http://localhost:{port}\n')
    app.run(debug=debug, host='0.0.0.0', port=port)
