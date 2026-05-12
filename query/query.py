from flask import Flask, request, render_template, Response, jsonify, redirect, url_for, session
from elasticsearch import Elasticsearch
import json
import jieba
import os
from bs4 import BeautifulSoup
import datetime

app = Flask(__name__, static_folder='../static')
app.config['SECRET_KEY'] = 'your_secret_key'

es = Elasticsearch(["http://localhost:9200"], verify_certs=False)
INDEX_NAME = "doc_index"
PAGE_SIZE = 15

USERS_FILE = 'users.json'
if not os.path.exists(USERS_FILE):
    with open(USERS_FILE, 'w') as f:
        json.dump([], f)

def load_users():
    with open(USERS_FILE, 'r') as f:
        try:
            users = json.load(f)
        except json.JSONDecodeError:
            users = []
    return users

def save_users(users):
    with open(USERS_FILE, 'w') as f:
        json.dump(users, f, indent=4)

def user_exists(user_id):
    users = load_users()
    return any(u['user_id'] == user_id for u in users)

def verify_user(user_id, password):
    users = load_users()
    return any(u['user_id'] == user_id and u['password'] == password for u in users)

def get_user(user_id):
    users = load_users()
    for u in users:
        if u['user_id'] == user_id:
            return u
    return None

def add_user(user_id, password, college, role):
    if user_exists(user_id):
        return False
    users = load_users()
    users.append({'user_id': user_id, 'password': password, 'college': college, 'role': role})
    save_users(users)
    return True

def read_logs(file_path):
    if os.path.exists(file_path):
        with open(file_path, 'r') as file:
            content = file.read()
            if content:
                try:
                    return json.loads(content)
                except json.JSONDecodeError:
                    return []
    return []

def write_logs(logs, file_path):
    with open(file_path, 'w') as file:
        json.dump(logs, file, indent=4)

def save_search_history(entry):
    log_file_path = 'query_log.json'
    logs = read_logs(log_file_path)
    entry['timestamp'] = datetime.datetime.now().isoformat()
    if 'user_id' in session:
        entry['user_id'] = session['user_id']
    logs.append(entry)
    if len(logs) > 100:
        logs = logs[-100:]
    write_logs(logs, log_file_path)


def site_search(query_term, page=1, page_size=15):
    body = {
        "query": {
            "multi_match": {
                "query": query_term,
                "fields": ["title", "content", "snapshot_text"]
            }
        },
        "from": (page - 1) * page_size,
        "size": page_size
    }
    return es.search(index=INDEX_NAME, body=body)

def get_field_config(search_in='all'):
    if search_in == 'title':
        return {"fields": ["title"], "weights": {"title": 2.0}}
    elif search_in == 'content':
        return {"fields": ["content"], "weights": {"content": 1.5}}
    else:  # 'all'
        return {"fields": ["title", "content", "snapshot_text"], "weights": {"title": 2.0, "content": 1.0, "snapshot_text": 1.0}}

def document_search(query_term, page=1, page_size=15, filetypes=None):
    SUPPORTED_FILETYPES = ['pdf', 'doc', 'docx', 'xls', 'xlsx']
    if not filetypes:
        filetypes = SUPPORTED_FILETYPES
    field_config = get_field_config('all')
    fields = field_config["fields"] + ["filename", "type"]
    weights = field_config["weights"].copy()
    weights.update({"filename": 1.5, "type": 1.0})

    body = {
        "query": {
            "bool": {
                "must": [
                    {
                        "multi_match": {
                            "query": query_term,
                            "fields": [f"{f}^{weights.get(f,1)}" for f in fields]
                        }
                    }
                ],
                "filter": [
                    {"terms": {"type": [ft.lower() for ft in filetypes]}}
                ]
            }
        },
        "from": (page - 1) * page_size,
        "size": page_size,
        "track_total_hits": True
    }
    return es.search(index=INDEX_NAME, body=body)

def phrase_search(query_term, page=1, page_size=15):
    field_config = get_field_config('all')
    fields = field_config["fields"]
    
    terms = list(jieba.cut(query_term))
    should_clauses = []
    for field in fields:
        must_terms = [{"match": {field: term}} for term in terms]
        should_clauses.append({
            "bool": {
                "must": must_terms
            }
        })
    body = {
        "query": {
            "bool": {
                "should": should_clauses,
                "minimum_should_match": 1
            }
        },
        "from": (page - 1) * page_size,
        "size": page_size,
        "track_total_hits": True
    }
    return es.search(index=INDEX_NAME, body=body)

def wildcard_search(query_term, page=1, page_size=15):
    field_config = get_field_config('all')
    fields = field_config["fields"]

    query_term = query_term.replace('？', '?').replace('＊', '*')
    if query_term.strip('*?') == '':
        return {"hits": {"total": {"value": 0}, "hits": []}}

    should_clauses = [
        {"wildcard": {field: {"value": f"*{query_term}*"}}}
        for field in fields
    ]
    body = {
        "query": {
            "bool": {
                "should": should_clauses,
                "minimum_should_match": 1
            }
        },
        "from": (page - 1) * page_size,
        "size": page_size,
        "track_total_hits": True
    }
    return es.search(index=INDEX_NAME, body=body)

def site_search(query_term, page=1, page_size=15):
    field_config = get_field_config('all')
    fields = field_config["fields"]
    weights = field_config["weights"]
    body = {
        "query": {
            "multi_match": {
                "query": query_term,
                "fields": [f"{f}^{weights.get(f,1)}" for f in fields]
            }
        },
        "from": (page - 1) * page_size,
        "size": page_size,
        "track_total_hits": True
    }
    return es.search(index=INDEX_NAME, body=body)

def extract_main_text_from_html(html):
    soup = BeautifulSoup(html, "html.parser")
    for tag in ['article', 'main']:
        main = soup.find(tag)
        if main and len(main.get_text(strip=True)) > 100:
            return main.get_text(separator='\n', strip=True)
    
    paragraphs = soup.find_all('p')
    if paragraphs:
        longest = max(paragraphs, key=lambda p: len(p.get_text()))
        if len(longest.get_text(strip=True)) > 50:
            return longest.get_text(strip=True)
    
    return soup.get_text(separator='\n', strip=True)

def get_snippet_from_snapshot(snapshot_hash):
    snapshot_dir = "D:/hw4/code/snapshots_1"
    snapshot_file_path = os.path.join(snapshot_dir, f"{snapshot_hash}.html")
    if os.path.exists(snapshot_file_path):
        with open(snapshot_file_path, 'r', encoding='utf-8') as file:
            raw_html = file.read()
        main_text = extract_main_text_from_html(raw_html)
        return main_text[:200] + "..." if main_text else ""
    return ""

@app.route("/", methods=["GET"])
def home():
    return render_template("search.html",
                           message=None,
                           logged_in=('user_id' in session),
                           user_id=session.get('user_id'),
                           college=session.get('college'),
                           role=session.get('role'))

def _calculate_boost(content, role, college, related_colleges):
    boost = 1.0
    if role == '教师':
        if any(tag in content.lower() for tag in ['学术', '科研', '实验室', '课题组']):
            boost *= 1.5
    elif role in ['本科生']:
        if any(tag in content.lower() for tag in ['学生', '奖学金', '实习', '竞赛', '社团']):
            boost *= 1.5
    elif role in ['研究生', '博士生']:
        if any(tag in content.lower() for tag in ['就业', '实习', '实验', '研究', '论文']):
            boost *= 1.5
   
    if college and college != '未设置':
        if college.lower() in content.lower():
            boost *= 1.5
        for related_college in related_colleges:
            if related_college.lower() in content.lower():
                boost *= 1.2
    return boost


@app.route("/search", methods=["GET", "POST"])
def search():
    if request.method == "POST":
        query_term = request.form.get("q", "").strip()
        query_type = request.form.get("type", "site")
        page = int(request.form.get("page", 1))
        filetypes = request.form.getlist("filetype")
        if not query_term:
            return render_template("search.html",
                                   message="请输入查询词",
                                   logged_in=('user_id' in session),
                                   user_id=session.get('user_id'),
                                   college=session.get('college'),
                                   role=session.get('role'))
        log_entry = {
            "query": query_term,
            "type": query_type,
            "timestamp": datetime.datetime.now().isoformat()
        }
        save_search_history(log_entry)
        if query_type == "document":
            response = document_search(query_term, page, PAGE_SIZE, filetypes=filetypes)
        elif query_type == "phrase":
            response = phrase_search(query_term, page, PAGE_SIZE)
        elif query_type == "wildcard":
            response = wildcard_search(query_term, page, PAGE_SIZE)
        else:
            response = site_search(query_term, page, PAGE_SIZE)
        hits_data = response.get("hits", {})
        total_results = hits_data.get("total", {}).get("value", 0)
        hits = hits_data.get("hits", [])
        results = []
        user_college = session.get('college')
        user_role = session.get('role')
        related_colleges = []  
        for hit in hits:
            snippet = ""
            snapshot_hash = hit["_source"].get("snapshot_hash", "")
            if snapshot_hash:
                snippet = get_snippet_from_snapshot(snapshot_hash)
            else:
                snippet = hit["_source"].get("snapshot_text", "")[:200] + "..."
            content = hit["_source"].get("content", "")
            boost = _calculate_boost(content, user_role, user_college, related_colleges)
            results.append({
                "title": hit["_source"].get("title", ""),
                "url": hit["_source"].get("url", ""),
                "snippet": snippet,
                "snapshot_hash": snapshot_hash,
                "filename": hit["_source"].get("filename", ""),
                "filetype": hit["_source"].get("type", ""),
                "date": hit["_source"].get("date", ""),  
                "college": hit["_source"].get("college", ""),
                "role": hit["_source"].get("role", ""),
                "boost": boost
            })
       
        def personalized_sort_key(item):
            score = 0
            if user_college and item.get("college") == user_college:
                score += 2
            if user_role and item.get("role") == user_role:
                score += 1
            
            return -(score + item.get("boost", 1))
        results.sort(key=personalized_sort_key)
        return render_template("search.html",
                               query=query_term,
                               results=results,
                               total_results=total_results,
                               page=page,
                               page_size=PAGE_SIZE,
                               logged_in=('user_id' in session),
                               user_id=session.get('user_id'),
                               college=user_college,
                               role=user_role,
                               filetypes=filetypes,
                               query_type=query_type)
    
    return render_template("search.html",
                           message=None,
                           logged_in=('user_id' in session),
                           user_id=session.get('user_id'),
                           college=session.get('college'),
                           role=session.get('role'))



@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        user_id = request.form.get("user_id", "").strip()
        password = request.form.get("password", "").strip()
        college = request.form.get("college", "").strip()
        role = request.form.get("role", "").strip()
        if not user_id or not password or not college or not role:
            return render_template("register.html", message="所有字段均为必填")
        if user_exists(user_id):
            return render_template("register.html", message="用户ID已存在，请更换")
        if add_user(user_id, password, college, role):
            return redirect(url_for('login'))
        else:
            return render_template("register.html", message="用户创建失败，请重试")
    return render_template("register.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user_id = request.form.get("user_id", "").strip()
        password = request.form.get("password", "").strip()
        if verify_user(user_id, password):
            session['user_id'] = user_id
            user = get_user(user_id)
            session['college'] = user.get('college')
            session['role'] = user.get('role')
            return redirect(url_for('home'))
        else:
            return render_template("login.html", message="用户名或密码错误")
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.pop('user_id', None)
    session.pop('college', None)
    session.pop('role', None)
    return redirect(url_for('home'))

@app.route("/history")
def history():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    log_file_path = 'query_log.json'
    logs = read_logs(log_file_path)
    user_logs = [log for log in logs if log.get('user_id') == session['user_id']]
    return render_template('history.html', history=user_logs)

@app.route("/get_recent_searches")
def get_recent_searches():
    log_file_path = 'query_log.json'
    logs = read_logs(log_file_path)
    if 'user_id' in session:
        logs = [l for l in logs if l.get('user_id') == session['user_id']]
    recent_searches = logs[-10:] if len(logs) > 10 else logs
    recent_searches.reverse()
    return jsonify(recent_searches)

@app.route("/autocomplete", methods=["GET"])
def autocomplete():
    query_term = request.args.get("q", "").strip()
    if not query_term:
        return jsonify([])
    query_body = {
        "query": {
            "prefix": {
                "title": query_term
            }
        },
        "size": 10,
        "_source": ["title"]
    }
    response = es.search(index=INDEX_NAME, body=query_body)
    hits = response.get("hits", {}).get("hits", [])
    suggestions = [hit["_source"].get("title", "") for hit in hits if "title" in hit["_source"]]
    return jsonify(suggestions)

@app.route("/snapshot")
def snapshot():
    snapshot_hash = request.args.get('snapshot_hash')
    if not snapshot_hash:
        return "Snapshot hash parameter is missing", 404
    snapshot_dir = "D:/hw4/code/snapshots_1"
    snapshot_file_path = os.path.join(snapshot_dir, f"{snapshot_hash}.html")
    if not os.path.exists(snapshot_file_path):
        return "No snapshot available for this hash", 404
   
    snapshot_time = datetime.datetime.fromtimestamp(os.path.getmtime(snapshot_file_path))
    
    title = ""
    try:
        resp = es.search(index=INDEX_NAME, body={
            "query": {"term": {"snapshot_hash": snapshot_hash}},
            "_source": ["title"]
        })
        hits = resp.get("hits", {}).get("hits", [])
        if hits:
            title = hits[0]["_source"].get("title", "")
    except Exception:
        title = ""
    with open(snapshot_file_path, 'r', encoding='utf-8') as file:
        raw_html = file.read()
    return render_template("snapshot.html",
                           raw_html=raw_html,
                           title=title,
                           snapshot_time=snapshot_time.strftime("%Y-%m-%d %H:%M:%S"))


@app.route("/user_home")
def user_home():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    user_id = session['user_id']
    log_file_path = 'query_log.json'
    logs = read_logs(log_file_path)
    user_logs = [log for log in logs if log.get('user_id') == user_id]
    user_logs.sort(key=lambda x: x.get('timestamp', ''), reverse=True)
    history_recommendations = []
    if user_logs:
        last_query = user_logs[0]["query"]
        resp = site_search(last_query, page=1, page_size=10)
        hits = resp.get("hits", {}).get("hits", [])
        user_role = session.get('role', '')
        user_college = session.get('college', '')
        related_colleges = []  
        scored_recs = []
        for hit in hits:
            content = hit["_source"].get("content", "")
            title = hit["_source"].get("title", "")
            url = hit["_source"].get("url", "#")
            boost = _calculate_boost(content, user_role, user_college, related_colleges)
            scored_recs.append({
                "title": title,
                "url": url,
                "boost": boost
            })
    
        scored_recs.sort(key=lambda x: x["boost"], reverse=True)
        history_recommendations = scored_recs[:5]
    return render_template("user_home.html",
                           user_id=user_id,
                           history_recommendations=history_recommendations)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)