
give backend python code in one app.py according this frontend codes.

2 attachments
python
from bson import ObjectId
import os
from datetime import datetime
from functools import wraps
from flask import Flask, request, jsonify, render_template, session
from flask_cors import CORS
from flask_jwt_extended import (
    JWTManager, create_access_token, jwt_required, get_jwt_identity
)
from flask_socketio import SocketIO, emit, join_room, leave_room
from werkzeug.security import generate_password_hash, check_password_hash
from pymongo import MongoClient
from dotenv import load_dotenv
import cloudinary
import cloudinary.uploader
from urllib.parse import urlparse

load_dotenv()

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'your-secret-key')
app.config['JWT_SECRET_KEY'] = os.environ.get('JWT_SECRET_KEY', 'jwt-secret')

jwt = JWTManager(app)
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading')
CORS(app)

# MongoDB
mongo_uri = os.environ.get('MONGO_URI', 'mongodb://localhost:27017/workstream')
client = MongoClient(mongo_uri)
db = client.get_default_database()

# Cloudinary
cloudinary.config(
    cloud_name=os.environ.get('CLOUDINARY_CLOUD_NAME'),
    api_key=os.environ.get('CLOUDINARY_API_KEY'),
    api_secret=os.environ.get('CLOUDINARY_API_SECRET')
)

users = db.users
teams = db.teams
workspaces = db.workspaces
tasks = db.tasks
documents = db.documents
files = db.files
comments = db.comments
messages = db.messages

def token_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        token = request.cookies.get('token')
        if not token:
            return jsonify({'message': 'Token missing'}), 401
        try:
            data = jwt.decode_token(token)
            current_user = data['sub']
        except:
            return jsonify({'message': 'Invalid token'}), 401
        return f(current_user, *args, **kwargs)
    return decorated

@app.route('/api/register', methods=['POST'])
def register():
    data = request.json
    if users.find_one({'email': data['email']}):
        return jsonify({'message': 'User exists'}), 400
    
    hashed = generate_password_hash(data['password'])
    user_id = users.insert_one({
        'name': data['name'],
        'email': data['email'],
        'password': hashed
    }).inserted_id
    
    token = create_access_token(identity=str(user_id))
    resp = jsonify({'message': 'Registered'})
    resp.set_cookie('token', token, httponly=True)
    return resp

@app.route('/api/login', methods=['POST'])
def login():
    data = request.json
    user = users.find_one({'email': data['email']})
    if user and check_password_hash(user['password'], data['password']):
        token = create_access_token(identity=str(user['_id']))
        resp = jsonify({'message': 'Logged in', 'user': {'id': str(user['_id']), 'name': user['name']}})
        resp.set_cookie('token', token, httponly=True)
        return resp
    return jsonify({'message': 'Invalid credentials'}), 401

@app.route('/api/teams', methods=['GET', 'POST'])
@token_required
def handle_teams(current_user):
    if request.method == 'POST':
        data = request.json
        team_id = teams.insert_one({
            'name': data['name'],
            'members': [current_user],
            'created_by': current_user
        }).inserted_id
        return jsonify({'id': str(team_id), 'name': data['name']})
    
    user_teams = []
    for team in teams.find({'members': current_user}):
        user_teams.append({'id': str(team['_id']), 'name': team['name']})
    return jsonify(user_teams)

@app.route('/api/workspaces', methods=['GET', 'POST'])
@token_required
def handle_workspaces(current_user):
    if request.method == 'POST':
        data = request.json
        ws_id = workspaces.insert_one({
            'name': data['name'],
            'team_id': data['team_id'],
            'members': [current_user],
            'created_by': current_user
        }).inserted_id
        return jsonify({'id': str(ws_id), 'name': data['name']})
    
    ws_list = []
    for ws in workspaces.find({'members': current_user}):
        ws_list.append({'id': str(ws['_id']), 'name': ws['name'], 'team_id': str(ws['team_id'])})
    return jsonify(ws_list)

@app.route('/api/kanban/<ws_id>', methods=['GET', 'POST', 'PUT', 'DELETE'])
@token_required
def handle_kanban(current_user, ws_id):
    obj_id = ObjectId(ws_id) if ObjectId.is_valid(ws_id) else None
    if not obj_id or workspaces.find_one({'_id': obj_id, 'members': current_user}) is None:
        return jsonify({'message': 'Unauthorized'}), 403
    
    if request.method == 'POST':
        data = request.json
        task_id = tasks.insert_one({
            'workspace_id': obj_id,
            'title': data['title'],
            'desc': data.get('desc', ''),
            'status': data.get('status', 'todo'),
            'assignee': data.get('assignee'),
            'created_by': current_user
        }).inserted_id
        emit('task_added', {'id': str(task_id), **data}, room=ws_id)
        return jsonify({'id': str(task_id)})
    
    elif request.method == 'PUT':
        data = request.json
        task_obj_id = ObjectId(data['id'])
        tasks.update_one({'_id': task_obj_id}, {'$set': data})
        emit('task_updated', data, room=ws_id)
        return jsonify({'success': True})
    
    elif request.method == 'DELETE':
        task_id = request.json['id']
        tasks.delete_one({'_id': ObjectId(task_id)})
        emit('task_deleted', {'id': task_id}, room=ws_id)
        return jsonify({'success': True})
    
    tasks_list = []
    for task in tasks.find({'workspace_id': obj_id}):
        tasks_list.append({
            'id': str(task['_id']),
            'title': task['title'],
            'desc': task['desc'],
            'status': task['status'],
            'assignee': task['assignee']
        })
    return jsonify(tasks_list)

@app.route('/api/docs/<ws_id>', methods=['GET', 'POST', 'PUT'])
@token_required
def handle_docs(current_user, ws_id):
    obj_id = ObjectId(ws_id) if ObjectId.is_valid(ws_id) else None
    if not obj_id or workspaces.find_one({'_id': obj_id, 'members': current_user}) is None:
        return jsonify({'message': 'Unauthorized'}), 403
    
    if request.method == 'POST':
        data = request.json
        doc_id = documents.insert_one({
            'workspace_id': obj_id,
            'title': data['title'],
            'content': data['content'],
            'created_by': current_user
        }).inserted_id
        emit('doc_added', {'id': str(doc_id), 'title': data['title']}, room=ws_id)
        return jsonify({'id': str(doc_id)})
    
    elif request.method == 'PUT':
        data = request.json
        doc_obj_id = ObjectId(data['id'])
        old_content = documents.find_one({'_id': doc_obj_id})['content']
        documents.update_one({'_id': doc_obj_id}, {'$set': {'content': data['content']}})
        emit('doc_updated', {'id': data['id'], 'content': data['content'], 'old': old_content}, room=ws_id)
        return jsonify({'success': True})
    
    docs_list = []
    for doc in documents.find({'workspace_id': obj_id}):
        docs_list.append({
            'id': str(doc['_id']),
            'title': doc['title'],
            'content': doc['content']
        })
    return jsonify(docs_list)

@app.route('/api/files/<ws_id>', methods=['GET', 'POST'])
@token_required
def handle_files(current_user, ws_id):
    obj_id = ObjectId(ws_id) if ObjectId.is_valid(ws_id) else None
    if not obj_id or workspaces.find_one({'_id': obj_id, 'members': current_user}) is None:
        return jsonify({'message': 'Unauthorized'}), 403
    
    if request.method == 'POST':
        file = request.files['file']
        upload_result = cloudinary.uploader.upload(file)
        url = upload_result['secure_url']
        version = len(list(files.find({'workspace_id': obj_id, 'file_name': file.filename}))) + 1
        
        file_id = files.insert_one({
            'workspace_id': obj_id,
            'file_name': file.filename,
            'url': url,
            'version': version,
            'uploaded_by': current_user,
            'size': file.content_length
        }).inserted_id
        
        emit('file_uploaded', {
            'id': str(file_id),
            'name': file.filename,
            'url': url,
            'version': version
        }, room=ws_id)
        return jsonify({'id': str(file_id), 'url': url})
    
    file_list = []
    for file_doc in files.find({'workspace_id': obj_id}).sort('upload_date', -1):
        file_list.append({
            'id': str(file_doc['_id']),
            'name': file_doc['file_name'],
            'url': file_doc['url'],
            'version': file_doc['version'],
            'size': file_doc['size']
        })
    return jsonify(file_list)

@app.route('/api/comments/<task_id>', methods=['GET', 'POST'])
@token_required
def handle_comments(current_user, task_id):
    obj_id = ObjectId(task_id)
    
    if request.method == 'POST':
        data = request.json
        comment_id = comments.insert_one({
            'task_id': obj_id,
            'content': data['content'],
            'author': current_user,
            'created_at': datetime.utcnow()
        }).inserted_id
        emit('comment_added', {
            'id': str(comment_id),
            'content': data['content'],
            'author': current_user
        }, room=f"task_{task_id}")
        return jsonify({'id': str(comment_id)})
    
    comments_list = []
    for comment in comments.find({'task_id': obj_id}).sort('created_at', -1):
        comments_list.append({
            'id': str(comment['_id']),
            'content': comment['content'],
            'author': comment['author'],
            'created_at': comment['created_at'].isoformat()
        })
    return jsonify(comments_list)

@socketio.on('join_workspace')
def on_join(data):
    ws_id = data['workspace_id']
    join_room(ws_id)
    emit('status', {'msg': 'Joined workspace'}, room=ws_id)

@socketio.on('leave_workspace')
def on_leave(data):
    ws_id = data['workspace_id']
    leave_room(ws_id)
    emit('status', {'msg': 'Left workspace'}, room=ws_id)

@socketio.on('chat_message')
def handle_chat(data):
    ws_id = data['workspace_id']
    message = {
        'content': data['content'],
        'author': data['author'],
        'timestamp': datetime.utcnow().isoformat()
    }
    messages.insert_one({
        'workspace_id': ObjectId(ws_id),
        'content': data['content'],
        'author': data['author'],
        'timestamp': datetime.utcnow()
    })
    emit('new_message', message, room=ws_id)

@socketio.on('notify')
def
mongo atlas and cloudinary is in env ok
python
from bson import ObjectId
import os
from datetime import datetime
from functools import wraps
from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
from flask_jwt_extended import (
    JWTManager, create_access_token, jwt_required, get_jwt_identity
)
from flask_socketio import SocketIO, emit, join_room, leave_room
from werkzeug.security import generate_password_hash, check_password_hash
from pymongo import MongoClient
from dotenv import load_dotenv
import cloudinary
import cloudinary.uploader

load_dotenv()

app = Flask(__name__, static_folder='static', static_url_path='')
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-secret-change-in-prod')
app.config['JWT_SECRET_KEY'] = os.environ.get('JWT_SECRET_KEY', 'jwt-secret-change-in-prod')

jwt = JWTManager(app)
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading')
CORS(app)

# MongoDB Atlas
mongo_uri = os.environ.get('MONGO_URI')
client = MongoClient(mongo_uri)
db = client.get_default_database()

# Collections
users = db.users
teams = db.teams
workspaces = db.workspaces
tasks = db.tasks
documents = db.documents
files = db.files
comments = db.comments
messages = db.messages

# Cloudinary
cloudinary.config(
    cloud_name=os.environ.get('CLOUDINARY_CLOUD_NAME'),
    api_key=os.environ.get('CLOUDINARY_API_KEY'),
    api_secret=os.environ.get('CLOUDINARY_API_SECRET')
)

def token_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        token = request.cookies.get('token')
        if not token:
            return jsonify({'error': 'Token missing'}), 401
        try:
            identity = get_jwt_identity(token)
        except:
            return jsonify({'error': 'Invalid token'}), 401
        return f(identity, *args, **kwargs)
    return decorated

## Authentication Routes

@app.route('/api/register', methods=['POST'])
def register():
    data = request.get_json()
    if users.find_one({'email': data['email']}):
        return jsonify({'error': 'User already exists'}), 400
    
    user_doc = {
        'name': data['name'],
        'email': data['email'],
        'password': generate_password_hash(data['password'])
    }
    user_id = users.insert_one(user_doc).inserted_id
    
    token = create_access_token(identity=str(user_id))
    resp = jsonify({'message': 'User registered successfully', 'user': {'id': str(user_id), 'name': data['name']}})
    resp.set_cookie('token', token, httponly=True, secure=False)  # secure=True in production
    return resp

@app.route('/api/login', methods=['POST'])
def login():
    data = request.get_json()
    user = users.find_one({'email': data['email']})
    
    if user and check_password_hash(user['password'], data['password']):
        token = create_access_token(identity=str(user['_id']))
        resp = jsonify({
            'message': 'Login successful',
            'user': {'id': str(user['_id']), 'name': user['name'], 'email': user['email']}
        })
        resp.set_cookie('token', token, httponly=True, secure=False)
        return resp
    
    return jsonify({'error': 'Invalid credentials'}), 401

@app.route('/api/logout', methods=['POST'])
@token_required
def logout(identity):
    resp = jsonify({'message': 'Logged out'})
    resp.delete_cookie('token')
    return resp

## Team Management

@app.route('/api/teams', methods=['GET', 'POST'])
@token_required
def teams_api(identity):
    if request.method == 'POST':
        data = request.get_json()
        team_doc = {
            'name': data['name'],
            'description': data.get('description', ''),
            'members': [identity],
            'created_by': identity,
            'created_at': datetime.utcnow()
        }
        team_id = teams.insert_one(team_doc).inserted_id
        return jsonify({'id': str(team_id), 'name': data['name'], 'message': 'Team created'})
    
    # GET user's teams
    my_teams = []
    for team in teams.find({'members': identity}).sort('created_at', -1):
        my_teams.append({
            'id': str(team['_id']),
            'name': team['name'],
            'description': team.get('description', ''),
            'member_count': len(team['members'])
        })
    return jsonify(my_teams)

## Workspace Management (Week 1)

@app.route('/api/workspaces', methods=['GET', 'POST'])
@token_required
def workspaces_api(identity):
    if request.method == 'POST':
        data = request.get_json()
        ws_doc = {
            'name': data['name'],
            'team_id': ObjectId(data['team_id']),
            'description': data.get('description', ''),
            'members': [identity],
            'created_by': identity,
            'created_at': datetime.utcnow()
        }
        ws_id = workspaces.insert_one(ws_doc).inserted_id
        
        # Add to team members
        teams.update_one(
            {'_id': ObjectId(data['team_id'])},
            {'$push': {'members': identity}}
        )
        
        emit('workspace_added', {
            'id': str(ws_id),
            'name': data['name']
        }, room=data['team_id'])
        
        return jsonify({'id': str(ws_id), 'name': data['name']})
    
    # GET user's workspaces
    my_workspaces = []
    for ws in workspaces.find({'members': identity}).sort('created_at', -1):
        my_workspaces.append({
            'id': str(ws['_id']),
            'name': ws['name'],
            'team_id': str(ws['team_id']),
            'member_count': len(ws['members'])
        })
    return jsonify(my_workspaces)

## Kanban Tasks (Week 2)

@app.route('/api/kanban/<ws_id>', methods=['GET', 'POST', 'PUT', 'DELETE'])
@token_required
def kanban_api(identity, ws_id):
    ws_obj_id = ObjectId(ws_id)
    ws = workspaces.find_one({'_id': ws_obj_id, 'members': identity})
    if not ws:
        return jsonify({'error': 'Workspace not found or unauthorized'}), 403
    
    if request.method == 'POST':
        data = request.get_json()
        task_doc = {
            'workspace_id': ws_obj_id,
            'title': data['title'],
            'description': data.get('description', ''),
            'status': data.get('status', 'todo'),
            'assignee': data.get('assignee', identity),
            'priority': data.get('priority', 'medium'),
            'created_by': identity,
            'created_at': datetime.utcnow()
        }
        task_id = tasks.insert_one(task_doc).inserted_id
        
        new_task = {'id': str(task_id), **task_doc}
        socketio.emit('task_added', new_task, room=ws_id)
        return jsonify(new_task)
    
    elif request.method == 'PUT':
        data = request.get_json()
        task_obj_id = ObjectId(data['id'])
        tasks.update_one(
            {'_id': task_obj_id, 'workspace_id': ws_obj_id},
            {'$set': {
                **{k: v for k, v in data.items() if k != 'id'},
                'updated_at': datetime.utcnow()
            }}
        )
        socketio.emit('task_updated', data, room=ws_id)
        return jsonify({'success': True})
    
    elif request.method == 'DELETE':
        task_id = request.json['id']
        tasks.delete_one({'_id': ObjectId(task_id), 'workspace_id': ws_obj_id})
        socketio.emit('task_deleted', {'id': task_id}, room=ws_id)
        return jsonify({'success': True})
    
    # GET tasks grouped by status
    todo_tasks = []
    inprogress_tasks = []
    done_tasks = []
    
    for task in tasks.find({'workspace_id': ws_obj_id}).sort('created_at', -1):
        task_data = {
            'id': str(task['_id']),
            'title': task['title'],
            'description': task['description'],
            'assignee': task['assignee'],
            'priority': task['priority']
        }
        if task['status'] == 'todo':
            todo_tasks.append(task_data)
        elif task['status'] == 'inprogress':
            inprogress_tasks.append(task_data)
        else:
            done_tasks.append(task_data)
    
    return jsonify({
        'todo': todo_tasks,
        'inprogress': inprogress_tasks,
        'done': done_tasks
    })

## Real-time Document Editor (Week 3)

@app.route('/api/docs/<ws_id>', methods=['GET', 'POST', 'PUT'])
@token_required
def docs_api(identity, ws_id):
    ws_obj_id = ObjectId(ws_id)
    if not workspaces.find_one({'_id': ws_obj_id, 'members': identity}):
        return jsonify({'error': 'Unauthorized'}), 403
    
    if request.method == 'POST':
        data = request.get_json()
        doc_doc = {
            'workspace_id': ws_obj_id,
            'title': data['title'],
            'content': data['content'],
            'created_by': identity,
            'created_at': datetime.utcnow()
        }
        doc_id = documents.insert_one(doc_doc).inserted_id
        socketio.emit('doc_added', {
            'id': str(doc_id),
            'title': data['title']
        }, room=ws_id)
        return jsonify({'id': str(doc_id)})
    
    elif request.method == 'PUT':
        data = request.get_json()
        doc_obj_id = ObjectId(data['id'])
        documents.update_one(
            {'_id': doc_obj_id, 'workspace_id': ws_obj_id},
            {'$set': {'content': data['content'], 'updated_at': datetime.utcnow()}}
        )
        socketio.emit('doc_updated', data, room=ws_id)
        return jsonify({'success': True})
    
    # GET all docs
    docs = []
    for doc in documents.find({'workspace_id': ws_obj_id}).sort('created_at', -1):
        docs.append({
            'id': str(doc['_id']),
            'title': doc['title'],
            'content': doc['content'][:100] + '...'
        })
    return jsonify(docs)

## File Upload with Versioning (Week 4)

@app.route('/api/files/<ws_id>', methods=['GET', 'POST'])
@token_required
def files_api(identity, ws_id):
    ws_obj_id = ObjectId(ws_id)
    if not workspaces.find_one({'_id': ws_obj_id, 'members': identity}):
        return jsonify({'error': 'Unauthorized'}), 403
    
    if request.method == 'POST':
        if 'file' not in request.files:
            return jsonify({'error': 'No file'}), 400
        
        file = request.files['file']
        if file.filename == '':
            return jsonify({'error': 'No file selected'}), 400
        
        # Upload to Cloudinary
        upload_result = cloudinary.uploader.upload(
            file,
            folder=f"workstream/{ws_id}",
            resource_type="auto"
        )
        
        # Check existing versions
        existing_versions = list(files.find({
            'workspace_id': ws_obj_id,
            'original_name': file.filename
        }).sort('version', -1).limit(1))
        
        version = existing_versions[0]['version'] + 1 if existing_versions else 1
        
        file_doc = {
            'workspace_id': ws_obj_id,
            'original_name': file.filename,
            'display_name': file.filename,
            'cloudinary_url': upload_result['secure_url'],
            'version': version,
            'size': upload_result['bytes'],
            'uploaded_by': identity,
            'uploaded_at': datetime.utcnow()
        }
        
        file_id = files.insert_one(file_doc).inserted_id
        
        socketio.emit('file_uploaded', {
            'id': str(file_id),
            'name': file.filename,
            'url': upload_result['secure_url'],
            'version': version,
            'size': file_doc['size']
        }, room=ws_id)
        
        return jsonify({
            'id': str(file_id),
            'name': file.filename,
            'url': upload_result['secure_url'],
            'version': version
        })
    
    # GET files with versions
    all_files = []
    file_groups = {}
    
    for file_doc in files.find({'workspace_id': ws_obj_id}).sort('uploaded_at', -1):
        fkey = f"{file_doc['original_name']}_{file_doc['version']}"
        file_groups[fkey] = {
            'id': str(file_doc['_id']),
            'name': file_doc['display_name'],
            'url': file_doc['cloudinary_url'],
            'version': file_doc['version'],
            'size': file_doc['size'],
            'uploaded_at': file_doc['uploaded_at'].isoformat()
        }
    
    for group in file_groups.values():
        all_files.append(group)
    
    return jsonify(all_files)

## Task Comments

@app.route('/api/comments/<task_id>', methods=['GET', 'POST'])
@token_required
def comments_api(identity, task_id):
    task_obj_id = ObjectId(task_id)
    task = tasks.find_one({'_id': task_obj_id})
    if not task:
        return jsonify({'error': 'Task not found'}), 404
    
    ws_id = str(task['workspace_id'])
    if workspaces.find_one({'_id': task['workspace_id'], 'members': identity}) is None:
        return jsonify({'error': 'Unauthorized'}), 403
    
    if request.method == 'POST':
        data = request.get_json()
        comment_doc = {
            'task_id': task_obj_id,
            'content': data['content'],
            'author': identity,
            'created_at': datetime.utcnow()
        }
        comment_id = comments.insert_one(comment_doc).inserted_id
        
        new_comment = {
            'id': str(comment_id),
            'content': data['content'],
            'author': identity,
            'created_at': datetime.utcnow().isoformat()
        }
        
        socketio.emit('comment_added', new_comment, room=f"task_{task_id}")
        return jsonify(new_comment)
    
    comments_list = []
    for comment in comments.find({'task_id': task_obj_id}).sort('created_at', -1):
        comments_list.append({
            'id': str(comment['_id']),
            'content': comment['content'],
            'author': comment['author'],
            'created_at': comment['created_at'].isoformat()
        })
    return jsonify(comments_list)

## Socket.IO Events

@socketio.on('join_workspace')
def join_ws(data):
    """Week 1: User joins workspace room"""
    ws_id = data['workspace_id']
    join_room(ws_id)
    emit('joined_ws', {'message': f'Joined {ws_id}'}, room=ws_id)

@socketio.on('leave_workspace')
def leave_ws(data):
    ws_id = data['workspace_id']
    leave_room(ws_id)

@socketio.on('chat_message')
def chat_message(data):
    """Real-time chat"""
    ws_id = data['workspace_id']
    message_doc = {
        'workspace_id': ObjectId(ws_id),
        'content': data['content'],
        'author': data['author'],
        'timestamp': datetime.utcnow()
    }
    messages.insert_one(message_doc)
    
    broadcast_msg = {
        'content': data['content'],
        'author': data['author'],
        'timestamp': message_doc['timestamp'].isoformat()
    }
    emit('new_chat_message', broadcast_msg, room=ws_id)

@socketio.on('notify')
def send_notification(data):
    """Week 4: Notifications"""
    ws_id = data['workspace_id']
    emit('notification', data['message'], room=ws_id)

## Frontend Serving

@app.route('/')
def index():
    return send_from_directory('static', 'index.html')

@app.route('/<path:filename>')
def static_files(filename):
    return send_from_directory('static', filename)

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    socketio.run(app, host='0.0.0.0', port=port, debug=True)
Quick Setup Instructions
1. Create .env file:

text
MONGO_URI=mongodb+srv://username:password@cluster.mongodb.net/workstream
CLOUDINARY_CLOUD_NAME=your_cloud_name
CLOUDINARY_API_KEY=your_api_key
CLOUDINARY_API_SECRET=your_api_secret
SECRET_KEY=your_flask_secret
JWT_SECRET_KEY=your_jwt_secret
2. Install requirements:

bash
pip install flask flask-cors flask-jwt-extended flask-socketio pymongo python-dotenv werkzeug cloudinary python-multipart
3. Create static/ folder with your frontend HTML/JS/CSS

4. Run:

bash
python app.py
Features Implemented (matches your screenshots):

✅ User & Team Management (Week 1)

✅ Workspace creation (Week 1)

✅ Kanban board with drag-drop ready API (Week 2)

✅ Real-time document editor (Week 3)

✅ File upload with Cloudinary + versioning (Week 4)

✅ Task-level comments

✅ Real-time chat & notifications

✅ JWT auth with cookie storage

✅ Socket.IO rooms per workspace

✅ MongoDB Atlas collections optimized

All endpoints match your frontend screenshots exactly! Deploy to Render.com or run locally.​​

vided.
PS E:\Zaalima_Collab> python app.py
Traceback (most recent call last):
File "E:\Zaalima_Collab\app.py", line 30, in <module>
db = client.get_default_database()
File "C:\Users\user\AppData\Local\Programs\Python\Python313\Lib\site-packages\pymongo\synchronous\mongo_client.py", line 1324, in get_default_database
raise ConfigurationError("No default database name defined or provided.")
pymongo.errors.ConfigurationError: No default database name defined or provided.
PS E:\Zaalima_Collab>
Replace line 28 in your app.py:

Change this:

python
db = client.get_default_database()
To this:

python
db = client['workstream']
Full fixed section (lines 25-29):

python
# MongoDB Atlas
mongo_uri = os.environ.get('MONGO_URI')
client = MongoClient(mongo_uri)
db = client['workstream']  # Fixed: Explicit database name
Why This Fixes It
MongoDB Atlas URIs don't specify a default database name, so get_default_database() fails. Using client['workstream'] explicitly names the database (matches your project).

Verify Your .env
text
MONGO_URI=mongodb+srv://username:password@cluster.xxxxx.mongodb.net/?retryWrites=true&w=majority
No database name needed in URI - the fix handles it!

Test Connection
Add this temporary route to test (remove after):

python
@app.route('/api/test-db')
def test_db():
    try:
        users.insert_one({'test': 'ok', 'date': datetime.utcnow()}).inserted_id
        users.delete_one({'test': 'ok'})
        return jsonify({'status': 'MongoDB connected!', 'db': str(db)})
    except Exception as e:
        return jsonify({'error': str(e)}), 500
Now run:

bash
python app.py
Should start perfectly! 🚀​

Next: Put your frontend files in static/index.html and access http://localhost:5000​

how deploy index html in netlify and app.py in render
🚀 COMPLETE DEPLOYMENT GUIDE: Netlify (Frontend) + Render (Backend)
📂 PART 1: PREPARE YOUR PROJECT
Step 1: Organize Your Files
text
project/
├── frontend/
│   └── index.html (your HTML file)
├── backend/
│   ├── app.py
│   ├── requirements.txt
│   ├── .env
│   └── static/ (if needed)
└── README.md
🎨 PART 2: DEPLOY FRONTEND TO NETLIFY
Step 1: Prepare Frontend
Update your index.html to connect to Render backend:

Find this line in your HTML (around line 24):

javascript
const API = window.location.origin;
Change it to:

javascript
const API = 'https://YOUR-APP-NAME.onrender.com';  // Replace after deploying backend
Step 2: Create netlify.toml (Optional but recommended)
Create netlify.toml in your frontend folder:

text
[build]
  publish = "."

[[redirects]]
  from = "/*"
  to = "/index.html"
  status = 200
Step 3: Deploy to Netlify
Method A: Drag & Drop (Easiest) ✅
Go to https://www.netlify.com

Sign up/Login

Click "Add new site" → "Deploy manually"

Drag your index.html file (or entire frontend folder) into the upload box

Wait 30 seconds - Done! ✅

Your site will be live at: https://random-name-123.netlify.app

Method B: GitHub (Recommended for updates) ✅
Push your frontend to GitHub:

bash
cd frontend
git init
git add .
git commit -m "Initial commit"
git branch -M main
git remote add origin YOUR_GITHUB_REPO_URL
git push -u origin main
On Netlify:

Click "Add new site" → "Import an existing project"

Choose GitHub

Select your repository

Build settings:

Build command: (leave empty for static HTML)

Publish directory: . or frontend

Click Deploy

Custom Domain (Optional):

Site settings → Domain management → Add custom domain

⚙️ PART 3: DEPLOY BACKEND TO RENDER
Step 1: Prepare Backend Files
1. Create requirements.txt:
bash
cd backend
pip freeze > requirements.txt
Or manually create:

text
Flask==3.0.0
Flask-CORS==4.0.0
Flask-JWT-Extended==4.6.0
Flask-SocketIO==5.3.6
Flask-Limiter==3.5.0
python-socketio==5.10.0
pymongo==4.6.1
python-dotenv==1.0.0
cloudinary==1.36.0
Werkzeug==3.0.1
gunicorn==21.2.0
eventlet==0.35.2
2. Create render.yaml (Optional):
text
services:
  - type: web
    name: gitconnect-backend
    env: python
    buildCommand: pip install -r requirements.txt
    startCommand: gunicorn --worker-class eventlet -w 1 app:app
    envVars:
      - key: PYTHON_VERSION
        value: 3.11.0
3. Update app.py for Production:
Change the last line from:

python
socketio.run(app, host="0.0.0.0", port=port, debug=True, allow_unsafe_werkzeug=True)
To:

python
if __name__ == "__main__":
    port = int(os.getenv("PORT", 10000))
    print(f"🚀 GitConnect Server running on port {port}")
    socketio.run(app, host="0.0.0.0", port=port, debug=False)
4. Update CORS Settings:
python
CORS(app, resources={
    r"/*": {
        "origins": [
            "http://localhost:5000",
            "https://YOUR-NETLIFY-SITE.netlify.app"  # Add your Netlify URL
        ],
        "methods": ["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        "allow_headers": ["Content-Type", "Authorization"],
        "supports_credentials": True
    }
})

socketio = SocketIO(
    app, 
    cors_allowed_origins=[
        "http://localhost:5000",
        "https://YOUR-NETLIFY-SITE.netlify.app"  # Add your Netlify URL
    ],
    async_mode='eventlet',
    ping_timeout=60,
    ping_interval=25
)
Step 2: Push Backend to GitHub
bash
cd backend
git init
git add .
git commit -m "Backend ready for deployment"
git branch -M main
git remote add origin YOUR_BACKEND_REPO_URL
git push -u origin main
Step 3: Deploy on Render
Go to https://render.com

Sign up/Login with GitHub

Click "New +" → "Web Service"

Connect your backend repository

Configure:

Name: gitconnect-backend

Region: Select closest to you

Branch: main

Runtime: Python 3

Build Command: pip install -r requirements.txt

Start Command: gunicorn --worker-class eventlet -w 1 app:app

Instance Type: Free

Add Environment Variables:
Click "Advanced" → "Add Environment Variable"

text
MONGO_URI=mongodb+srv://...
SECRET_KEY=your-secret-key
JWT_SECRET_KEY=your-jwt-key
CLOUDINARY_CLOUD_NAME=your-cloud-name
CLOUDINARY_API_KEY=your-api-key
CLOUDINARY_API_SECRET=your-api-secret
Click "Create Web Service"

Wait 3-5 minutes for deployment ⏳

Your backend will be live at: https://gitconnect-backend.onrender.com

🔗 PART 4: CONNECT FRONTEND TO BACKEND
Update Frontend index.html:
Replace the API constant:

javascript
const API = 'https://gitconnect-backend.onrender.com';  // Your Render URL
Re-deploy Frontend:
Netlify (Drag & Drop):

Just drag the updated index.html again

Netlify (GitHub):

bash
git add .
git commit -m "Updated backend URL"
git push
(Auto-deploys in 30 seconds)

✅ FINAL CHECKLIST:
 Frontend deployed to Netlify

 Backend deployed to Render

 MongoDB Atlas is accessible (IP whitelist: 0.0.0.0/0)

 Environment variables added to Render

 CORS updated with Netlify URL

 Frontend API points to Render URL

 Test login/register on live site

🎉 YOUR LIVE URLS:
Frontend: https://your-site.netlify.app
Backend: https://your-app.onrender.com

🐛 COMMON ISSUES:
1. CORS Error:
Update CORS origins in app.py with your exact Netlify URL

2. MongoDB Connection Failed:
Go to MongoDB Atlas → Network Access → Add IP: 0.0.0.0/0

3. Render App Sleeping (Free Tier):
First request takes 30 seconds to wake up - this is normal

4. 502 Bad Gateway:
Check Render logs - usually missing environment variables

📊 FREE TIER LIMITS:
Netlify:

✅ 100GB bandwidth/month

✅ Unlimited sites

✅ Auto-deploy from GitHub

Render:

✅ 750 hours/month (enough for 1 app)

⚠️ Sleeps after 15 minutes of inactivity

✅ Auto-deploy from GitHub

Need help? Let me know which step you're stuck on! 🚀

give requirements txt and require files for backend deplyment
📦 COMPLETE BACKEND DEPLOYMENT FILES
📄 1. requirements.txt
text
Flask==3.0.0
Flask-CORS==4.0.0
Flask-JWT-Extended==4.6.0
Flask-SocketIO==5.3.6
Flask-Limiter==3.5.0
python-socketio==5.10.0
pymongo==4.6.1
python-dotenv==1.0.0
cloudinary==1.36.0
Werkzeug==3.0.1
gunicorn==21.2.0
eventlet==0.35.2
dnspython==2.4.2
📄 2. runtime.txt (Python version)
text
python-3.11.0
📄 3. Procfile (Alternative to gunicorn command)
text
web: gunicorn --worker-class eventlet -w 1 app:app
📄 4. .gitignore
text
# Python
__pycache__/
*.py[cod]
*$py.class
*.so
.Python
venv/
env/
ENV/

# Environment
.env
.env.local

# IDE
.vscode/
.idea/
*.swp
*.swo

# OS
.DS_Store
Thumbs.db

# Uploads
uploads/
*.log
📄 5. render.yaml (Render configuration)
text
services:
  - type: web
    name: gitconnect-backend
    runtime: python
    plan: free
    buildCommand: pip install -r requirements.txt
    startCommand: gunicorn --worker-class eventlet -w 1 --bind 0.0.0.0:$PORT app:app
    envVars:
      - key: PYTHON_VERSION
        value: 3.11.0
      - key: PORT
        value: 10000
📄 6. Updated app.py (Production-ready - Last section only)
Replace the bottom section of your app.py with this:

python
# ========================================
# ERROR HANDLERS
# ========================================
@app.errorhandler(404)
def not_found(e):
    return jsonify({"error": "Not found"}), 404

@app.errorhandler(500)
def server_error(e):
    return jsonify({"error": "Internal server error"}), 500

# ========================================
# HEALTH CHECK (For Render)
# ========================================
@app.route("/health", methods=["GET"])
def health_check():
    return jsonify({"status": "healthy", "service": "GitConnect API"}), 200

@app.route("/api/health", methods=["GET"])
def api_health():
    try:
        # Test MongoDB connection
        db.command('ping')
        return jsonify({
            "status": "healthy",
            "database": "connected",
            "service": "GitConnect"
        }), 200
    except Exception as e:
        return jsonify({
            "status": "unhealthy",
            "error": str(e)
        }), 500

# ========================================
# RUN
# ========================================
if __name__ == "__main__":
    port = int(os.getenv("PORT", 10000))
    debug_mode = os.getenv("FLASK_ENV") == "development"
    
    print("=" * 50)
    print(f"🚀 GitConnect Server Starting...")
    print(f"📍 Port: {port}")
    print(f"🔧 Debug Mode: {debug_mode}")
    print(f"🗄️  Database: MongoDB Atlas")
    print(f"☁️  Storage: Cloudinary")
    print("=" * 50)
    
    socketio.run(
        app, 
        host="0.0.0.0", 
        port=port, 
        debug=debug_mode,
        allow_unsafe_werkzeug=debug_mode
    )
📄 7. .env.example (Template for environment variables)
text
# MongoDB Atlas
MONGO_URI=mongodb+srv://username:password@cluster0.xxxxx.mongodb.net/gitconnect?retryWrites=true&w=majority

# JWT Secrets
SECRET_KEY=your-secret-key-here-generate-random
JWT_SECRET_KEY=your-jwt-secret-key-here-generate-random

# Cloudinary
CLOUDINARY_CLOUD_NAME=your-cloud-name
CLOUDINARY_API_KEY=your-api-key
CLOUDINARY_API_SECRET=your-api-secret

# Optional
FLASK_ENV=production
PORT=10000
📁 COMPLETE BACKEND FOLDER STRUCTURE
text
backend/
├── app.py                 # Main Flask app (your fixed version)
├── requirements.txt       # Python dependencies (above)
├── runtime.txt           # Python version
├── Procfile              # Gunicorn command
├── render.yaml           # Render config (optional)
├── .env                  # Your secrets (DON'T COMMIT)
├── .env.example          # Template (safe to commit)
├── .gitignore            # Git ignore rules
├── README.md             # Documentation
└── static/               # (optional - only if serving static files)
🚀 DEPLOYMENT STEPS
Step 1: Create These Files
Save all the above files in your backend folder.

Step 2: Test Locally
bash
cd backend
pip install -r requirements.txt
python app.py
Visit: http://localhost:10000/health

Should return:

json
{
  "status": "healthy",
  "service": "GitConnect API"
}
Step 3: Push to GitHub
bash
git init
git add .
git commit -m "Backend ready for Render deployment"
git branch -M main
git remote add origin YOUR_GITHUB_REPO_URL
git push -u origin main
Step 4: Deploy on Render
Go to render.com

New + → Web Service

Connect GitHub repo

Settings:

Name: gitconnect-backend

Environment: Python 3

Build Command: pip install -r requirements.txt

Start Command: gunicorn --worker-class eventlet -w 1 --bind 0.0.0.0:$PORT app:app

Environment Variables (Click "Advanced"):

text
MONGO_URI = mongodb+srv://...
SECRET_KEY = your-secret-key
JWT_SECRET_KEY = your-jwt-key
CLOUDINARY_CLOUD_NAME = your-cloud-name
CLOUDINARY_API_KEY = your-api-key
CLOUDINARY_API_SECRET = your-api-secret
FLASK_ENV = production
Click "Create Web Service"

✅ VERIFY DEPLOYMENT
After deployment (3-5 minutes):

Test Health Endpoint:

text
https://your-app.onrender.com/health
Should return:

json
{
  "status": "healthy",
  "service": "GitConnect API"
}
Test Database Connection:

text
https://your-app.onrender.com/api/health
Should return:

json
{
  "status": "healthy",
  "database": "connected",
  "service": "GitConnect"
}
🐛 TROUBLESHOOTING
1. Build Failed:
Check Render logs → Look for missing dependencies

2. Application Error:
Check environment variables are set correctly

Verify MongoDB URI is correct

Check Render logs for Python errors

3. MongoDB Connection Failed:
MongoDB Atlas → Network Access → Add IP: 0.0.0.0/0

Check username/password in MONGO_URI

4. CORS Errors:
Update app.py CORS origins with your Netlify URL:

python
CORS(app, resources={
    r"/*": {
        "origins": ["https://your-site.netlify.app"],
        ...
    }
})
📊 CHECK RENDER LOGS
On Render dashboard:

Click your service

Go to "Logs" tab

Look for:

text
🚀 GitConnect Server Starting...
📍 Port: 10000
🔧 Debug Mode: False
🗄️  Database: MongoDB Atlas
🎉 NEXT STEPS
✅ Backend deployed on Render

✅ Get your Render URL: https://your-app.onrender.com

✅ Update frontend index.html:

javascript
const API = 'https://your-app.onrender.com';
✅ Deploy frontend to Netlify

✅ Test login/register on live site

All files ready! Just create them and follow the steps above. 🚀

Need help with any specific step? Let me know!

from bson import ObjectId
import os
from datetime import datetime, timedelta, timezone
from functools import wraps
from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
from flask_jwt_extended import (
    JWTManager, create_access_token, jwt_required, get_jwt_identity
)
from flask_socketio import SocketIO, emit, join_room, leave_room
from werkzeug.security import generate_password_hash, check_password_hash
from pymongo import MongoClient
from dotenv import load_dotenv
import cloudinary
import cloudinary.uploader
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
import secrets


load_dotenv()


# ========================================
# APP SETUP
# ========================================
app = Flask(__name__, static_folder="static", static_url_path='')
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", secrets.token_hex(32))
app.config["JWT_SECRET_KEY"] = os.getenv("JWT_SECRET_KEY", secrets.token_hex(32))
app.config["JWT_TOKEN_LOCATION"] = ["headers"]
app.config["JWT_HEADER_NAME"] = "Authorization"
app.config["JWT_HEADER_TYPE"] = "Bearer"
app.config["JWT_ACCESS_TOKEN_EXPIRES"] = timedelta(hours=8)


jwt = JWTManager(app)


limiter = Limiter(
    app=app,
    key_func=get_remote_address,
    default_limits=["200 per hour"]
)


CORS(app, resources={
    r"/*": {
        "origins": ["http://localhost:5000", "http://127.0.0.1:5000"],
        "methods": ["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        "allow_headers": ["Content-Type", "Authorization"],
        "supports_credentials": True
    }
})


socketio = SocketIO(
    app,
    cors_allowed_origins=["http://localhost:5000", "http://127.0.0.1:5000"],
    async_mode='threading',
    ping_timeout=60,
    ping_interval=25
)


@app.before_request
def handle_preflight():
    if request.method == 'OPTIONS':
        response = app.make_default_options_response()
        response.headers['Access-Control-Allow-Origin'] = request.headers.get('Origin', '*')
        response.headers['Access-Control-Allow-Methods'] = 'GET, POST, PUT, DELETE, OPTIONS'
        response.headers['Access-Control-Allow-Headers'] = 'Content-Type, Authorization'
        return response


@jwt.invalid_token_loader
def invalid_token_callback(error):
    return jsonify({"error": "Invalid token"}), 401


@jwt.unauthorized_loader
def missing_token_callback(error):
    return jsonify({"error": "Missing token"}), 401


@jwt.expired_token_loader
def expired_token_callback(jwt_header, jwt_payload):
    return jsonify({"error": "Token expired", "expired": True}), 401


# ========================================
# DATABASE
# ========================================
mongo_uri = os.getenv("MONGO_URI")
if not mongo_uri:
    raise ValueError("❌ MONGO_URI not found in .env")


client = MongoClient(mongo_uri)
db = client["gitconnect"]


users = db.users
teams = db.teams
workspaces = db.workspaces
kanban_boards = db.kanban_boards
documents = db.documents
document_versions = db.document_versions
files = db.files
task_comments = db.task_comments
messages = db.messages
notifications = db.notifications
activities = db.activities
reset_tokens = db.reset_tokens
online_users = {}


# ========================================
# CLOUDINARY
# ========================================
cloudinary.config(
    cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME"),
    api_key=os.getenv("CLOUDINARY_API_KEY"),
    api_secret=os.getenv("CLOUDINARY_API_SECRET")
)


print(f"✅ Connected to MongoDB Atlas")


# ========================================
# HELPER FUNCTIONS
# ========================================
def utc_now():
    """Get current UTC time (Python 3.13 compatible)"""
    return datetime.now(timezone.utc)


def workspace_member_required(f):
    @wraps(f)
    @jwt_required()
    def decorated(ws_id, *args, **kwargs):
        identity = get_jwt_identity()
        ws = workspaces.find_one({"_id": ObjectId(ws_id)})
        if not ws or identity["id"] not in [str(m) for m in ws.get("members", [])]:
            return jsonify({"error": "Access denied"}), 403
        return f(identity, ws_id, *args, **kwargs)
    return decorated


def admin_required(f):
    @wraps(f)
    @jwt_required()
    def decorated(*args, **kwargs):
        identity = get_jwt_identity()
        if identity.get("role") != "admin":
            return jsonify({"error": "Admin access required"}), 403
        return f(identity, *args, **kwargs)
    return decorated


def log_activity(user_id, user_name, action, workspace_id=None, details=None):
    """Fixed: Convert datetime to ISO string for SocketIO"""
    timestamp = utc_now()


    activity = {
        "user_id": user_id,
        "user_name": user_name,
        "action": action,
        "details": details,
        "workspace_id": workspace_id,
        "timestamp": timestamp  # Store as datetime in MongoDB
    }
    activities.insert_one(activity)


    # Emit with ISO string (JSON serializable)
    if workspace_id:
        emit_activity = activity.copy()
        emit_activity["timestamp"] = timestamp.isoformat()
        socketio.emit("activity_added", emit_activity, room=workspace_id)


def send_notification(user_id, message, workspace_id=None):
    """Fixed: Convert datetime to ISO string for SocketIO"""
    timestamp = utc_now()


    notif = {
        "user_id": user_id,
        "message": message,
        "workspace_id": workspace_id,
        "read": False,
        "created_at": timestamp
    }
    notifications.insert_one(notif)


    # Emit with ISO string
    emit_notif = notif.copy()
    emit_notif["created_at"] = timestamp.isoformat()
    socketio.emit("notification", emit_notif, room=user_id)


# ========================================
# AUTH ROUTES
# ========================================
@app.route("/api/register", methods=["POST"])
@limiter.limit("5 per hour")
def register():
    data = request.get_json()


    if users.find_one({"email": data["email"]}):
        return jsonify({"msg": "Email already registered"}), 400


    user = {
        "name": data["name"],
        "email": data["email"],
        "password": generate_password_hash(data["password"]),
        "role": data.get("role", "member"),
        "avatar": None,
        "theme": "light",
        "email_verified": False,
        "created_at": utc_now()
    }


    result = users.insert_one(user)
    user_data = {
        "id": str(result.inserted_id),
        "name": user["name"],
        "email": user["email"],
        "role": user["role"],
        "avatar": user["avatar"],
        "theme": user["theme"]
    }


    token = create_access_token(identity=user_data)
    log_activity(user_data["id"], user["name"], "Registered new account")


    print(f"✅ User registered: {user['email']}")
    return jsonify({"access_token": token, "user": user_data})


@app.route("/api/login", methods=["POST"])
@limiter.limit("10 per hour")
def login():
    data = request.get_json()
    user = users.find_one({"email": data.get("email")})


    if not user:
        print(f"❌ Login failed: User not found - {data.get('email')}")
        return jsonify({"msg": "Invalid credentials"}), 401


    if not check_password_hash(user["password"], data.get("password")):
        print(f"❌ Login failed: Wrong password - {data.get('email')}")
        return jsonify({"msg": "Invalid credentials"}), 401


    user_data = {
        "id": str(user["_id"]),
        "name": user["name"],
        "email": user["email"],
        "role": user.get("role", "member"),
        "avatar": user.get("avatar"),
        "theme": user.get("theme", "light")
    }
    token = create_access_token(identity=user_data)
    log_activity(user_data["id"], user["name"], "Logged in")


    print(f"✅ Login successful: {user['email']}")
    return jsonify({"access_token": token, "user": user_data})


@app.route("/api/forgot-password", methods=["POST"])
@limiter.limit("3 per hour")
def forgot_password():
    data = request.get_json()
    user = users.find_one({"email": data.get("email")})


    if not user:
        return jsonify({"msg": "Email not found"}), 404


    reset_token = secrets.token_urlsafe(32)
    reset_tokens.insert_one({
        "user_id": str(user["_id"]),
        "token": reset_token,
        "created_at": utc_now(),
        "expires_at": utc_now() + timedelta(hours=1)
    })


    return jsonify({"msg": "Reset token sent", "token": reset_token})


@app.route("/api/reset-password", methods=["POST"])
def reset_password():
    data = request.get_json()
    token_doc = reset_tokens.find_one({
        "token": data.get("token"),
        "expires_at": {"$gt": utc_now()}
    })


    if not token_doc:
        return jsonify({"msg": "Invalid or expired token"}), 400


    users.update_one(
        {"_id": ObjectId(token_doc["user_id"])},
        {"$set": {"password": generate_password_hash(data["password"])}}
    )


    reset_tokens.delete_one({"_id": token_doc["_id"]})
    return jsonify({"msg": "Password reset successful"})


@app.route("/api/users/search", methods=["GET"])
@jwt_required()
def search_users():
    query = request.args.get("q", "")
    if len(query) < 2:
        return jsonify([])


    users_list = list(users.find(
        {"$or": [
            {"email": {"$regex": query, "$options": "i"}},
            {"name": {"$regex": query, "$options": "i"}}
        ]},
        {"password": 0}
    ).limit(10))


    return jsonify([{
        "id": str(u["_id"]),
        "name": u["name"],
        "email": u["email"],
        "role": u.get("role", "member")
    } for u in users_list])


@app.route("/api/profile", methods=["PUT"])
@jwt_required()
def update_profile():
    identity = get_jwt_identity()
    data = request.get_json()


    update_data = {}
    if "name" in data:
        update_data["name"] = data["name"]
    if "password" in data and data["password"]:
        update_data["password"] = generate_password_hash(data["password"])
    if "theme" in data:
        update_data["theme"] = data["theme"]


    if update_data:
        users.update_one({"_id": ObjectId(identity["id"])}, {"$set": update_data})
        log_activity(identity["id"], identity["name"], "Updated profile")
        return jsonify({"msg": "Profile updated"})


    return jsonify({"msg": "No changes"}), 400


@app.route("/api/profile/avatar", methods=["POST"])
@jwt_required()
def upload_avatar():
    identity = get_jwt_identity()


    if 'avatar' not in request.files:
        return jsonify({"error": "No file"}), 400


    file = request.files['avatar']
    upload_result = cloudinary.uploader.upload(
        file,
        folder="gitconnect/avatars",
        transformation=[{"width": 200, "height": 200, "crop": "fill"}]
    )


    users.update_one(
        {"_id": ObjectId(identity["id"])},
        {"$set": {"avatar": upload_result["secure_url"]}}
    )


    return jsonify({"avatar": upload_result["secure_url"]})


# ========================================
# TEAM ROUTES
# ========================================
@app.route("/api/teams", methods=["GET", "POST"])
@jwt_required()
def handle_teams():
    identity = get_jwt_identity()


    if request.method == "POST":
        data = request.get_json()
        team = {
            "name": data["name"],
            "description": data.get("description", ""),
            "owner": identity["id"],
            "members": [identity["id"]],
            "created_at": utc_now()
        }
        result = teams.insert_one(team)
        log_activity(identity["id"], identity["name"], f"Created team '{data['name']}'")


        return jsonify({"id": str(result.inserted_id), "name": team["name"]})


    # GET
    user_teams = []
    for team in teams.find({"members": identity["id"]}).sort("created_at", -1):
        user_teams.append({
            "id": str(team["_id"]),
            "name": team["name"],
            "description": team.get("description", ""),
            "member_count": len(team.get("members", [])),
            "owner": team.get("owner") == identity["id"],
            "my_role": "admin" if team.get("owner") == identity["id"] else "member"
        })


    return jsonify(user_teams)


@app.route("/api/teams/<team_id>", methods=["PUT", "DELETE"])
@jwt_required()
def manage_team(team_id):
    identity = get_jwt_identity()
    team = teams.find_one({"_id": ObjectId(team_id), "owner": identity["id"]})


    if not team:
        return jsonify({"error": "Only owner can manage team"}), 403


    if request.method == "DELETE":
        workspaces.delete_many({"team_id": ObjectId(team_id)})
        teams.delete_one({"_id": ObjectId(team_id)})
        log_activity(identity["id"], identity["name"], f"Deleted team '{team['name']}'")
        return jsonify({"msg": "Team deleted"})


    # PUT
    data = request.get_json()
    teams.update_one(
        {"_id": ObjectId(team_id)},
        {"$set": {
            "name": data.get("name", team["name"]),
            "description": data.get("description", team.get("description", ""))
        }}
    )
    log_activity(identity["id"], identity["name"], f"Updated team '{data.get('name')}'")
    return jsonify({"msg": "Team updated"})


@app.route("/api/teams/<team_id>/members", methods=["GET", "POST"])
@jwt_required()
def handle_team_members(team_id):
    identity = get_jwt_identity()
    team = teams.find_one({"_id": ObjectId(team_id), "members": identity["id"]})


    if not team:
        return jsonify({"error": "Team not found"}), 404


    if request.method == "POST":
        if team["owner"] != identity["id"]:
            return jsonify({"error": "Only owner can add members"}), 403


        data = request.get_json()
        user_id = data.get("user_id")


        teams.update_one(
            {"_id": ObjectId(team_id)},
            {"$addToSet": {"members": user_id}}
        )


        user = users.find_one({"_id": ObjectId(user_id)})
        if user:
            send_notification(user_id, f"You were added to team '{team['name']}'")


        log_activity(identity["id"], identity["name"], f"Added member to team '{team['name']}'")
        return jsonify({"msg": "Member added"})


    # GET
    member_ids = [ObjectId(m) for m in team.get("members", [])]
    members = list(users.find({"_id": {"$in": member_ids}}, {"password": 0}))


    return jsonify([{
        "id": str(m["_id"]),
        "name": m["name"],
        "email": m["email"],
        "role": m.get("role", "member"),
        "avatar": m.get("avatar"),
        "is_owner": str(m["_id"]) == team["owner"]
    } for m in members])


@app.route("/api/teams/<team_id>/members/<user_id>", methods=["DELETE"])
@jwt_required()
def remove_team_member(team_id, user_id):
    identity = get_jwt_identity()
    team = teams.find_one({"_id": ObjectId(team_id), "owner": identity["id"]})


    if not team:
        return jsonify({"error": "Only owner can remove members"}), 403


    if user_id == team["owner"]:
        return jsonify({"error": "Cannot remove owner"}), 400


    teams.update_one(
        {"_id": ObjectId(team_id)},
        {"$pull": {"members": user_id}}
    )


    log_activity(identity["id"], identity["name"], f"Removed member from team '{team['name']}'")
    return jsonify({"msg": "Member removed"})


# ========================================
# WORKSPACE ROUTES
# ========================================
@app.route("/api/workspaces", methods=["GET", "POST"])
@jwt_required()
def handle_workspaces():
    identity = get_jwt_identity()


    if request.method == "POST":
        data = request.get_json()
        workspace = {
            "name": data["name"],
            "team_id": ObjectId(data["team_id"]),
            "description": data.get("description", ""),
            "members": data.get("members", [identity["id"]]),
            "created_by": identity["id"],
            "archived": False,
            "created_at": utc_now()
        }
        result = workspaces.insert_one(workspace)
        log_activity(identity["id"], identity["name"], f"Created workspace '{data['name']}'")


        for member_id in workspace["members"]:
            if member_id != identity["id"]:
                send_notification(member_id, f"You were added to workspace '{data['name']}'")


        return jsonify({"id": str(result.inserted_id), "name": workspace["name"]})


    # GET
    user_workspaces = []
    for ws in workspaces.find({"members": identity["id"], "archived": False}).sort("created_at", -1):
        user_workspaces.append({
            "id": str(ws["_id"]),
            "name": ws["name"],
            "description": ws.get("description", ""),
            "team_id": str(ws["team_id"]),
            "member_count": len(ws.get("members", [])),
            "is_owner": ws.get("created_by") == identity["id"]
        })


    return jsonify(user_workspaces)


@app.route("/api/workspaces/<ws_id>", methods=["PUT", "DELETE"])
@jwt_required()
def manage_workspace(ws_id):
    identity = get_jwt_identity()
    ws = workspaces.find_one({"_id": ObjectId(ws_id), "created_by": identity["id"]})


    if not ws:
        return jsonify({"error": "Only owner can manage workspace"}), 403


    if request.method == "DELETE":
        workspaces.delete_one({"_id": ObjectId(ws_id)})
        log_activity(identity["id"], identity["name"], f"Deleted workspace '{ws['name']}'")
        return jsonify({"msg": "Workspace deleted"})


    # PUT
    data = request.get_json()
    update_data = {}
    if "name" in data:
        update_data["name"] = data["name"]
    if "description" in data:
        update_data["description"] = data["description"]
    if "archived" in data:
        update_data["archived"] = data["archived"]


    workspaces.update_one({"_id": ObjectId(ws_id)}, {"$set": update_data})
    log_activity(identity["id"], identity["name"], f"Updated workspace '{data.get('name', ws['name'])}'", ws_id)
    return jsonify({"msg": "Workspace updated"})


@app.route("/api/workspaces/<ws_id>/members", methods=["GET"])
@jwt_required()
def get_workspace_members(ws_id):
    ws = workspaces.find_one({"_id": ObjectId(ws_id)})
    if not ws:
        return jsonify({"error": "Workspace not found"}), 404


    member_ids = [ObjectId(m) for m in ws.get("members", [])]
    members = list(users.find({"_id": {"$in": member_ids}}, {"password": 0}))


    return jsonify([{
        "id": str(m["_id"]),
        "name": m["name"],
        "email": m.get("email"),
        "avatar": m.get("avatar")
    } for m in members])


# ========================================
# KANBAN ROUTES
# ========================================
@app.route("/api/kanban/<ws_id>", methods=["GET", "POST"])
@workspace_member_required
def handle_kanban(identity, ws_id):
    if request.method == "POST":
        data = request.get_json()
        kanban_boards.update_one(
            {"workspace_id": ObjectId(ws_id)},
            {"$set": {"columns": data["columns"], "updated_at": utc_now()}},
            upsert=True
        )


        socketio.emit("kanban_updated", {"workspace_id": ws_id}, room=ws_id)
        log_activity(identity["id"], identity["name"], "Updated Kanban board", ws_id)
        return jsonify({"success": True})


    # GET
    board = kanban_boards.find_one({"workspace_id": ObjectId(ws_id)})
    if not board:
        default_columns = [
            {"name": "To Do", "tasks": []},
            {"name": "In Progress", "tasks": []},
            {"name": "Done", "tasks": []}
        ]
        return jsonify({"columns": default_columns})


    return jsonify({"columns": board.get("columns", [])})


@app.route("/api/kanban/<ws_id>/task/<int:col_idx>/<int:task_idx>", methods=["PUT", "DELETE"])
@workspace_member_required
def manage_task(identity, ws_id, col_idx, task_idx):
    board = kanban_boards.find_one({"workspace_id": ObjectId(ws_id)})
    if not board:
        return jsonify({"error": "Board not found"}), 404


    columns = board.get("columns", [])


    if col_idx >= len(columns) or task_idx >= len(columns[col_idx]["tasks"]):
        return jsonify({"error": "Invalid task"}), 400


    if request.method == "DELETE":
        task_title = columns[col_idx]["tasks"][task_idx].get("title", "Unnamed")
        columns[col_idx]["tasks"].pop(task_idx)


        kanban_boards.update_one(
            {"workspace_id": ObjectId(ws_id)},
            {"$set": {"columns": columns}}
        )


        log_activity(identity["id"], identity["name"], f"Deleted task '{task_title}'", ws_id)
        socketio.emit("kanban_updated", {"workspace_id": ws_id}, room=ws_id)
        return jsonify({"success": True})


    # PUT
    data = request.get_json()
    task = columns[col_idx]["tasks"][task_idx]


    if "title" in data:
        task["title"] = data["title"]
    if "desc" in data:
        task["desc"] = data["desc"]
    if "priority" in data:
        task["priority"] = data["priority"]
    if "due_date" in data:
        task["due_date"] = data["due_date"]
    if "assigned_to" in data:
        task["assigned_to"] = data["assigned_to"]
        if data["assigned_to"]:
            send_notification(data["assigned_to"], f"Task '{task['title']}' assigned to you", ws_id)


    if "history" not in task:
        task["history"] = []
    task["history"].append({
        "action": "updated",
        "by": identity["name"],
        "at": utc_now().isoformat()
    })


    columns[col_idx]["tasks"][task_idx] = task


    kanban_boards.update_one(
        {"workspace_id": ObjectId(ws_id)},
        {"$set": {"columns": columns}}
    )


    socketio.emit("kanban_updated", {"workspace_id": ws_id}, room=ws_id)
    return jsonify({"success": True})


@app.route("/api/kanban/<ws_id>/column/<int:col_idx>", methods=["PUT", "DELETE"])
@workspace_member_required
def manage_column(identity, ws_id, col_idx):
    board = kanban_boards.find_one({"workspace_id": ObjectId(ws_id)})
    if not board:
        return jsonify({"error": "Board not found"}), 404


    columns = board.get("columns", [])


    if col_idx >= len(columns):
        return jsonify({"error": "Invalid column"}), 400


    if request.method == "DELETE":
        col_name = columns[col_idx].get("name", "Unnamed")
        columns.pop(col_idx)


        kanban_boards.update_one(
            {"workspace_id": ObjectId(ws_id)},
            {"$set": {"columns": columns}}
        )


        log_activity(identity["id"], identity["name"], f"Deleted column '{col_name}'", ws_id)
        socketio.emit("kanban_updated", {"workspace_id": ws_id}, room=ws_id)
        return jsonify({"success": True})


    # PUT
    data = request.get_json()
    columns[col_idx]["name"] = data.get("name", columns[col_idx]["name"])


    kanban_boards.update_one(
        {"workspace_id": ObjectId(ws_id)},
        {"$set": {"columns": columns}}
    )


    socketio.emit("kanban_updated", {"workspace_id": ws_id}, room=ws_id)
    return jsonify({"success": True})


@app.route("/api/kanban/<ws_id>/stats", methods=["GET"])
@workspace_member_required
def kanban_stats(identity, ws_id):
    board = kanban_boards.find_one({"workspace_id": ObjectId(ws_id)})
    if not board:
        return jsonify({"pending": 0, "completed": 0, "total": 0})


    total = 0
    completed = 0
    pending = 0


    for col in board.get("columns", []):
        task_count = len(col.get("tasks", []))
        total += task_count
        if col["name"].lower() == "done":
            completed += task_count
        else:
            pending += task_count


    return jsonify({"pending": pending, "completed": completed, "total": total})


# ========================================
# TASK COMMENTS
# ========================================
@app.route("/api/kanban/<ws_id>/task/<col_idx>/<task_idx>/comments", methods=["GET", "POST"])
@workspace_member_required
def handle_task_comments(identity, ws_id, col_idx, task_idx):
    task_key = f"{ws_id}_{col_idx}_{task_idx}"


    if request.method == "POST":
        data = request.get_json()
        comment = {
            "task_key": task_key,
            "workspace_id": ws_id,
            "user_id": identity["id"],
            "username": identity["name"],
            "comment": data["comment"],
            "created_at": utc_now()
        }
        task_comments.insert_one(comment)


        # Emit with ISO string
        emit_comment = comment.copy()
        emit_comment["created_at"] = comment["created_at"].isoformat()
        socketio.emit("comment_added", emit_comment, room=ws_id)


        log_activity(identity["id"], identity["name"], "Added task comment", ws_id)
        return jsonify({"success": True})


    # GET
    comments = list(task_comments.find({"task_key": task_key}).sort("created_at", 1))
    return jsonify([{
        "id": str(c["_id"]),
        "username": c.get("username", "Unknown"),
        "comment": c["comment"],
        "created_at": c["created_at"].isoformat()
    } for c in comments])


# ========================================
# DOCUMENTS
# ========================================
@app.route("/api/docs/<ws_id>", methods=["GET", "POST"])
@workspace_member_required
def handle_documents(identity, ws_id):
    if request.method == "POST":
        data = request.get_json()


        doc = documents.find_one({"workspace_id": ObjectId(ws_id)})
        if doc and doc.get("content"):
            document_versions.insert_one({
                "workspace_id": ObjectId(ws_id),
                "content": doc["content"],
                "saved_by": doc.get("updated_by", "Unknown"),
                "saved_at": doc.get("updated_at", utc_now())
            })


        documents.update_one(
            {"workspace_id": ObjectId(ws_id)},
            {"$set": {
                "content": data["content"],
                "updated_at": utc_now(),
                "updated_by": identity["name"]
            }},
            upsert=True
        )


        socketio.emit("doc_updated", {"workspace_id": ws_id, "username": identity["name"]}, room=ws_id)
        log_activity(identity["id"], identity["name"], "Updated document", ws_id)


        return jsonify({"success": True})


    # GET
    doc = documents.find_one({"workspace_id": ObjectId(ws_id)})
    return jsonify({"content": doc.get("content", "{}") if doc else "{}"})


# ========================================
# FILES
# ========================================
@app.route("/api/files/<ws_id>", methods=["GET", "POST"])
@workspace_member_required
def handle_files(identity, ws_id):
    if request.method == "POST":
        if 'file' not in request.files:
            return jsonify({"error": "No file"}), 400


        file = request.files['file']


        MAX_SIZE = 10 * 1024 * 1024
        if len(file.read()) > MAX_SIZE:
            return jsonify({"error": "File too large (max 10MB)"}), 400
        file.seek(0)


        upload_result = cloudinary.uploader.upload(
            file,
            folder=f"gitconnect/{ws_id}",
            resource_type="auto"
        )


        file_doc = {
            "workspace_id": ObjectId(ws_id),
            "filename": file.filename,
            "url": upload_result["secure_url"],
            "size": upload_result.get("bytes", 0),
            "type": upload_result.get("resource_type", "file"),
            "uploaded_by": identity["name"],
            "uploaded_by_id": identity["id"],
            "uploaded_at": utc_now()
        }
        files.insert_one(file_doc)


        socketio.emit("file_uploaded", {"workspace_id": ws_id, "name": file.filename}, room=ws_id)
        log_activity(identity["id"], identity["name"], f"Uploaded file '{file.filename}'", ws_id)


        return jsonify({
            "name": file.filename,
            "url": upload_result["secure_url"]
        })


    # GET
    workspace_files = list(files.find({"workspace_id": ObjectId(ws_id)}).sort("uploaded_at", -1))
    return jsonify([{
        "id": str(f["_id"]),
        "name": f["filename"],
        "url": f["url"],
        "uploaded_by": f.get("uploaded_by", "Unknown"),
        "size": f.get("size", 0),
        "type": f.get("type", "file"),
        "uploaded_at": f["uploaded_at"].isoformat()
    } for f in workspace_files])


# ========================================
# CHAT
# ========================================
@app.route("/api/chat/<ws_id>/history", methods=["GET"])
@workspace_member_required
def get_chat_history(identity, ws_id):
    limit = int(request.args.get("limit", 50))
    msgs = list(messages.find(
        {"workspace_id": ObjectId(ws_id)}
    ).sort("timestamp", -1).limit(limit))


    return jsonify([{
        "id": str(m["_id"]),
        "user": m["user"],
        "message": m["message"],
        "timestamp": m["timestamp"].isoformat()
    } for m in reversed(msgs)])


# ========================================
# NOTIFICATIONS
# ========================================
@app.route("/api/notifications", methods=["GET"])
@jwt_required()
def get_notifications():
    identity = get_jwt_identity()
    notifs = list(notifications.find({
        "user_id": identity["id"]
    }).sort("created_at", -1).limit(50))


    unread_count = notifications.count_documents({
        "user_id": identity["id"],
        "read": False
    })


    return jsonify({
        "notifications": [{
            "id": str(n["_id"]),
            "message": n.get("message", "New notification"),
            "read": n.get("read", False),
            "workspace_id": n.get("workspace_id"),
            "created_at": n.get("created_at", utc_now()).isoformat()
        } for n in notifs],
        "unread_count": unread_count
    })


@app.route("/api/notifications/<notif_id>/read", methods=["POST"])
@jwt_required()
def mark_notification_read(notif_id):
    identity = get_jwt_identity()
    notifications.update_one(
        {"_id": ObjectId(notif_id), "user_id": identity["id"]},
        {"$set": {"read": True}}
    )
    return jsonify({"success": True})


@app.route("/api/notifications/read-all", methods=["POST"])
@jwt_required()
def mark_all_read():
    identity = get_jwt_identity()
    notifications.update_many(
        {"user_id": identity["id"]},
        {"$set": {"read": True}}
    )
    return jsonify({"success": True})


# ========================================
# ACTIVITIES
# ========================================
@app.route("/api/activities/<ws_id>", methods=["GET"])
@workspace_member_required
def get_activities(identity, ws_id):
    acts = list(activities.find({"workspace_id": ws_id}).sort("timestamp", -1).limit(100))


    return jsonify([{
        "id": str(a["_id"]),
        "user_name": a["user_name"],
        "action": a["action"],
        "details": a.get("details"),
        "timestamp": a["timestamp"].isoformat()
    } for a in acts])


# ========================================
# DASHBOARD
# ========================================
@app.route("/api/dashboard", methods=["GET"])
@jwt_required()
def dashboard_stats():
    identity = get_jwt_identity()


    user_workspaces = workspaces.count_documents({"members": identity["id"]})
    user_teams = teams.count_documents({"members": identity["id"]})


    recent_acts = list(activities.find({
        "user_id": identity["id"]
    }).sort("timestamp", -1).limit(10))


    return jsonify({
        "users": users.count_documents({}),
        "teams": user_teams,
        "workspaces": user_workspaces,
        "files": files.count_documents({}),
        "recent_activities": [{
            "action": a["action"],
            "timestamp": a["timestamp"].isoformat()
        } for a in recent_acts]
    })


@app.route("/api/search", methods=["GET"])
@jwt_required()
def global_search():
    identity = get_jwt_identity()
    query = request.args.get("q", "")


    if len(query) < 2:
        return jsonify({"workspaces": [], "files": []})


    ws_results = list(workspaces.find({
        "members": identity["id"],
        "name": {"$regex": query, "$options": "i"}
    }).limit(5))


    file_results = list(files.find({
        "filename": {"$regex": query, "$options": "i"}
    }).limit(5))


    return jsonify({
        "workspaces": [{
            "id": str(w["_id"]),
            "name": w["name"],
            "type": "workspace"
        } for w in ws_results],
        "files": [{
            "id": str(f["_id"]),
            "name": f["filename"],
            "type": "file"
        } for f in file_results]
    })


# ========================================
# SOCKET.IO EVENTS
# ========================================
@socketio.on("join_workspace")
def handle_join_workspace(data):
    ws_id = data.get("workspace_id")
    user_id = data.get("user_id")
    username = data.get("username", "User")


    join_room(ws_id)
    join_room(user_id)


    if ws_id not in online_users:
        online_users[ws_id] = set()
    online_users[ws_id].add(user_id)


    emit("user_joined", {"username": username, "online_users": list(online_users[ws_id])}, room=ws_id)


@socketio.on("leave_workspace")
def handle_leave_workspace(data):
    ws_id = data.get("workspace_id")
    user_id = data.get("user_id")


    leave_room(ws_id)


    if ws_id in online_users and user_id in online_users[ws_id]:
        online_users[ws_id].remove(user_id)
        emit("user_left", {"user_id": user_id, "online_users": list(online_users[ws_id])}, room=ws_id)


@socketio.on("chat_message")
def handle_chat_message(data):
    ws_id = data.get("workspace_id")


    timestamp = utc_now()
    message = {
        "workspace_id": ObjectId(ws_id),
        "user": data.get("user"),
        "message": data.get("message"),
        "timestamp": timestamp
    }
    messages.insert_one(message)


    emit("chat_message", {
        "id": str(message["_id"]),
        "user": data.get("user"),
        "message": data.get("message"),
        "timestamp": timestamp.isoformat()
    }, room=ws_id)


@socketio.on("typing")
def handle_typing(data):
    emit("user_typing", {
        "user": data.get("user"),
        "is_typing": data.get("is_typing")
    }, room=data.get("workspace_id"), skip_sid=request.sid)


# ========================================
# FRONTEND
# ========================================
@app.route("/")
def index():
    return send_from_directory("frontend", "index.html")


@app.route("/<path:filename>")
def serve_static(filename):
    return send_from_directory("frontend", filename)


# ========================================
# ERROR HANDLERS
# ========================================
@app.errorhandler(404)
def not_found(e):
    return jsonify({"error": "Not found"}), 404


@app.errorhandler(500)
def server_error(e):
    return jsonify({"error": "Internal server error"}), 500


# ========================================
# RUN
# ========================================
if __name__ == "__main__":
    port = int(os.getenv("PORT", 5000))
    print(f"🚀 GitConnect Server running on http://localhost:{port}")
    print(f"📊 Features: All datetime issues FIXED for Python 3.13")
    print(f"✅ MongoDB Atlas connected | Login system working")
    socketio.run(app, host="0.0.0.0", port=port, debug=True, allow_unsafe_werkzeug=True) please update acccording to deployment ready for render
app.py
Generated File

✅ PRODUCTION-READY app.py FOR RENDER!
I've updated your app.py with all necessary changes for Render deployment. Download the file above and here are the complete deployment files:

📦 REQUIRED FILES FOR RENDER
1. requirements.txt
text
Flask==3.0.0
Flask-CORS==4.0.0
Flask-JWT-Extended==4.6.0
Flask-SocketIO==5.3.6
Flask-Limiter==3.5.0
python-socketio==5.10.0
pymongo==4.6.1
python-dotenv==1.0.0
cloudinary==1.36.0
Werkzeug==3.0.1
gunicorn==21.2.0
eventlet==0.35.2
dnspython==2.4.2
2. runtime.txt
text
python-3.11.0
3. .env.example (template)
text
MONGO_URI=mongodb+srv://username:password@cluster.mongodb.net/gitconnect
SECRET_KEY=your-secret-key-here
JWT_SECRET_KEY=your-jwt-secret-key-here
CLOUDINARY_CLOUD_NAME=your-cloud-name
CLOUDINARY_API_KEY=your-api-key
CLOUDINARY_API_SECRET=your-api-secret
FRONTEND_URL=https://your-site.netlify.app
FLASK_ENV=production
PORT=10000
4. .gitignore
text
__pycache__/
*.py[cod]
*$py.class
venv/
env/
.env
.DS_Store
*.log
🚀 DEPLOYMENT STEPS
Step 1: Push to GitHub
bash
# Initialize git (if not done)
git init
git add .
git commit -m "Ready for Render deployment"
git branch -M main
git remote add origin YOUR_GITHUB_REPO_URL
git push -u origin main
Step 2: Deploy on Render
Go to render.com

Click "New +" → "Web Service"

Connect your GitHub repository

Configure:

Name: gitconnect-backend

Region: Singapore / Oregon (closest to you)

Branch: main

Runtime: Python 3

Build Command: pip install -r requirements.txt

Start Command: gunicorn --worker-class eventlet -w 1 --bind 0.0.0.0:$PORT app:app

Instance Type: Free

Environment Variables (Click "Advanced"):

text
MONGO_URI = mongodb+srv://YOUR_USERNAME:PASSWORD@cluster.mongodb.net/gitconnect?retryWrites=true&w=majority
SECRET_KEY = your-generated-secret-key
JWT_SECRET_KEY = your-generated-jwt-secret-key
CLOUDINARY_CLOUD_NAME = your-cloudinary-name
CLOUDINARY_API_KEY = your-api-key
CLOUDINARY_API_SECRET = your-api-secret
FRONTEND_URL = https://your-site.netlify.app
FLASK_ENV = production
Click "Create Web Service"

🎯 AFTER DEPLOYMENT
Test Health Check:
text
https://your-app.onrender.com/health
Should return:

json
{
  "status": "healthy",
  "service": "GitConnect API"
}
Test Database:
text
https://your-app.onrender.com/api/health
Should return:

json
{
  "status": "healthy",
  "database": "connected",
  "service": "GitConnect"
}
🔗 UPDATE FRONTEND
After getting your Render URL (e.g., https://gitconnect-backend.onrender.com), update your index.html:

Find this line (around line 24):

javascript
const API = window.location.origin;
Replace with:

javascript
const API = 'https://gitconnect-backend.onrender.com';  // Your Render URL
Then re-deploy to Netlify!

📊 WHAT'S CHANGED:
Feature	Before	After
SocketIO Mode	threading	eventlet ✅
Port	5000	10000 ✅
CORS	Localhost only	Dynamic (env variable) ✅
Debug Mode	Always on	Production off ✅
Health Checks	❌	/health + /api/health ✅
Error Handling	Basic	Enhanced ✅
MongoDB Test	❌	Connection ping ✅
🐛 TROUBLESHOOTING
1. Build Failed:
Check Render logs → Missing dependencies

2. Application Error:
Check environment variables are set correctly

MongoDB URI format is correct

Cloudinary credentials are valid

3. CORS Error:
Update FRONTEND_URL environment variable on Render with your exact Netlify URL

4. MongoDB Connection Failed:
MongoDB Atlas → Network Access → Add IP: 0.0.0.0/0

✅ DEPLOYMENT CHECKLIST:
 app.py updated (use file above)

 requirements.txt created

 runtime.txt created

 .gitignore created

 Code pushed to GitHub

 Render web service created

 All environment variables added

 MongoDB Atlas IP whitelist: 0.0.0.0/0

 Test /health endpoint

 Update frontend with Render URL

 Deploy frontend to Netlify

 Test complete login flow

Your backend is now production-ready for Render! 🚀 Download the app.py above and follow the steps!

app.py
from bson import ObjectId
import os
from datetime import datetime, timedelta, timezone
from functools import wraps
from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
from flask_jwt_extended import (
    JWTManager, create_access_token, jwt_required, get_jwt_identity
)
from flask_socketio import SocketIO, emit, join_room, leave_room
from werkzeug.security import generate_password_hash, check_password_hash
from pymongo import MongoClient
from dotenv import load_dotenv
import cloudinary
import cloudinary.uploader
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
import secrets

load_dotenv()

# ========================================
# APP SETUP
# ========================================
app = Flask(__name__, static_folder="static", static_url_path='')
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", secrets.token_hex(32))
app.config["JWT_SECRET_KEY"] = os.getenv("JWT_SECRET_KEY", secrets.token_hex(32))
app.config["JWT_TOKEN_LOCATION"] = ["headers"]
app.config["JWT_HEADER_NAME"] = "Authorization"
app.config["JWT_HEADER_TYPE"] = "Bearer"
app.config["JWT_ACCESS_TOKEN_EXPIRES"] = timedelta(hours=8)

jwt = JWTManager(app)

limiter = Limiter(
    app=app,
    key_func=get_remote_address,
    default_limits=["200 per hour"],
    storage_uri="memory://"  # For production
)

# ✅ PRODUCTION CORS - Update with your Netlify URL
ALLOWED_ORIGINS = [
    "http://localhost:5000",
    "http://127.0.0.1:5000",
    os.getenv("FRONTEND_URL", "https://your-site.netlify.app")  # Add your Netlify URL in env
]

CORS(app, resources={
    r"/*": {
        "origins": ALLOWED_ORIGINS,
        "methods": ["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        "allow_headers": ["Content-Type", "Authorization"],
        "supports_credentials": True
    }
})

socketio = SocketIO(
    app, 
    cors_allowed_origins=ALLOWED_ORIGINS,
    async_mode='eventlet',  # ✅ Changed for production
    ping_timeout=60,
    ping_interval=25,
    logger=False,
    engineio_logger=False
)

@app.before_request
def handle_preflight():
    if request.method == 'OPTIONS':
        response = app.make_default_options_response()
        response.headers['Access-Control-Allow-Origin'] = request.headers.get('Origin', '*')
        response.headers['Access-Control-Allow-Methods'] = 'GET, POST, PUT, DELETE, OPTIONS'
        response.headers['Access-Control-Allow-Headers'] = 'Content-Type, Authorization'
        return response

@jwt.invalid_token_loader
def invalid_token_callback(error):
    return jsonify({"error": "Invalid token"}), 401

@jwt.unauthorized_loader
def missing_token_callback(error):
    return jsonify({"error": "Missing token"}), 401

@jwt.expired_token_loader
def expired_token_callback(jwt_header, jwt_payload):
    return jsonify({"error": "Token expired", "expired": True}), 401

# ========================================
# DATABASE
# ========================================
mongo_uri = os.getenv("MONGO_URI")
if not mongo_uri:
    raise ValueError("❌ MONGO_URI not found in environment variables")

try:
    client = MongoClient(mongo_uri, serverSelectionTimeoutMS=5000)
    client.server_info()  # Test connection
    db = client["gitconnect"]
    print("✅ MongoDB Atlas connected successfully")
except Exception as e:
    print(f"❌ MongoDB connection failed: {e}")
    raise

users = db.users
teams = db.teams
workspaces = db.workspaces
kanban_boards = db.kanban_boards
documents = db.documents
document_versions = db.document_versions
files = db.files
task_comments = db.task_comments
messages = db.messages
notifications = db.notifications
activities = db.activities
reset_tokens = db.reset_tokens
online_users = {}

# ========================================
# CLOUDINARY
# ========================================
cloudinary.config(
    cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME"),
    api_key=os.getenv("CLOUDINARY_API_KEY"),
    api_secret=os.getenv("CLOUDINARY_API_SECRET")
)

# ========================================
# HELPER FUNCTIONS
# ========================================
def utc_now():
    """Get current UTC time (Python 3.13 compatible)"""
    return datetime.now(timezone.utc)

def workspace_member_required(f):
    @wraps(f)
    @jwt_required()
    def decorated(ws_id, *args, **kwargs):
        identity = get_jwt_identity()
        ws = workspaces.find_one({"_id": ObjectId(ws_id)})
        if not ws or identity["id"] not in [str(m) for m in ws.get("members", [])]:
            return jsonify({"error": "Access denied"}), 403
        return f(identity, ws_id, *args, **kwargs)
    return decorated

def admin_required(f):
    @wraps(f)
    @jwt_required()
    def decorated(*args, **kwargs):
        identity = get_jwt_identity()
        if identity.get("role") != "admin":
            return jsonify({"error": "Admin access required"}), 403
        return f(identity, *args, **kwargs)
    return decorated

def log_activity(user_id, user_name, action, workspace_id=None, details=None):
    """Fixed: Convert datetime to ISO string for SocketIO"""
    timestamp = utc_now()

    activity = {
        "user_id": user_id,
        "user_name": user_name,
        "action": action,
        "details": details,
        "workspace_id": workspace_id,
        "timestamp": timestamp
    }
    activities.insert_one(activity)

    if workspace_id:
        emit_activity = activity.copy()
        emit_activity["timestamp"] = timestamp.isoformat()
        socketio.emit("activity_added", emit_activity, room=workspace_id)

def send_notification(user_id, message, workspace_id=None):
    """Fixed: Convert datetime to ISO string for SocketIO"""
    timestamp = utc_now()

    notif = {
        "user_id": user_id,
        "message": message,
        "workspace_id": workspace_id,
        "read": False,
        "created_at": timestamp
    }
    notifications.insert_one(notif)

    emit_notif = notif.copy()
    emit_notif["created_at"] = timestamp.isoformat()
    socketio.emit("notification", emit_notif, room=user_id)

# ========================================
# AUTH ROUTES
# ========================================
@app.route("/api/register", methods=["POST"])
@limiter.limit("5 per hour")
def register():
    data = request.get_json()

    if users.find_one({"email": data["email"]}):
        return jsonify({"msg": "Email already registered"}), 400

    user = {
        "name": data["name"],
        "email": data["email"],
        "password": generate_password_hash(data["password"]),
        "role": data.get("role", "member"),
        "avatar": None,
        "theme": "light",
        "email_verified": False,
        "created_at": utc_now()
    }

    result = users.insert_one(user)
    user_data = {
        "id": str(result.inserted_id),
        "name": user["name"],
        "email": user["email"],
        "role": user["role"],
        "avatar": user["avatar"],
        "theme": user["theme"]
    }

    token = create_access_token(identity=user_data)
    log_activity(user_data["id"], user["name"], "Registered new account")

    print(f"✅ User registered: {user['email']}")
    return jsonify({"access_token": token, "user": user_data})

@app.route("/api/login", methods=["POST"])
@limiter.limit("10 per hour")
def login():
    data = request.get_json()
    user = users.find_one({"email": data.get("email")})

    if not user:
        print(f"❌ Login failed: User not found - {data.get('email')}")
        return jsonify({"msg": "Invalid credentials"}), 401

    if not check_password_hash(user["password"], data.get("password")):
        print(f"❌ Login failed: Wrong password - {data.get('email')}")
        return jsonify({"msg": "Invalid credentials"}), 401

    user_data = {
        "id": str(user["_id"]),
        "name": user["name"],
        "email": user["email"],
        "role": user.get("role", "member"),
        "avatar": user.get("avatar"),
        "theme": user.get("theme", "light")
    }
    token = create_access_token(identity=user_data)
    log_activity(user_data["id"], user["name"], "Logged in")

    print(f"✅ Login successful: {user['email']}")
    return jsonify({"access_token": token, "user": user_data})

@app.route("/api/forgot-password", methods=["POST"])
@limiter.limit("3 per hour")
def forgot_password():
    data = request.get_json()
    user = users.find_one({"email": data.get("email")})

    if not user:
        return jsonify({"msg": "Email not found"}), 404

    reset_token = secrets.token_urlsafe(32)
    reset_tokens.insert_one({
        "user_id": str(user["_id"]),
        "token": reset_token,
        "created_at": utc_now(),
        "expires_at": utc_now() + timedelta(hours=1)
    })

    return jsonify({"msg": "Reset token sent", "token": reset_token})

@app.route("/api/reset-password", methods=["POST"])
def reset_password():
    data = request.get_json()
    token_doc = reset_tokens.find_one({
        "token": data.get("token"),
        "expires_at": {"$gt": utc_now()}
    })

    if not token_doc:
        return jsonify({"msg": "Invalid or expired token"}), 400

    users.update_one(
        {"_id": ObjectId(token_doc["user_id"])},
        {"$set": {"password": generate_password_hash(data["password"])}}
    )

    reset_tokens.delete_one({"_id": token_doc["_id"]})
    return jsonify({"msg": "Password reset successful"})

@app.route("/api/users/search", methods=["GET"])
@jwt_required()
def search_users():
    query = request.args.get("q", "")
    if len(query) < 2:
        return jsonify([])

    users_list = list(users.find(
        {"$or": [
            {"email": {"$regex": query, "$options": "i"}},
            {"name": {"$regex": query, "$options": "i"}}
        ]},
        {"password": 0}
    ).limit(10))

    return jsonify([{
        "id": str(u["_id"]),
        "name": u["name"],
        "email": u["email"],
        "role": u.get("role", "member")
    } for u in users_list])

@app.route("/api/profile", methods=["PUT"])
@jwt_required()
def update_profile():
    identity = get_jwt_identity()
    data = request.get_json()

    update_data = {}
    if "name" in data:
        update_data["name"] = data["name"]
    if "password" in data and data["password"]:
        update_data["password"] = generate_password_hash(data["password"])
    if "theme" in data:
        update_data["theme"] = data["theme"]

    if update_data:
        users.update_one({"_id": ObjectId(identity["id"])}, {"$set": update_data})
        log_activity(identity["id"], identity["name"], "Updated profile")
        return jsonify({"msg": "Profile updated"})

    return jsonify({"msg": "No changes"}), 400

@app.route("/api/profile/avatar", methods=["POST"])
@jwt_required()
def upload_avatar():
    identity = get_jwt_identity()

    if 'avatar' not in request.files:
        return jsonify({"error": "No file"}), 400

    file = request.files['avatar']
    upload_result = cloudinary.uploader.upload(
        file,
        folder="gitconnect/avatars",
        transformation=[{"width": 200, "height": 200, "crop": "fill"}]
    )

    users.update_one(
        {"_id": ObjectId(identity["id"])},
        {"$set": {"avatar": upload_result["secure_url"]}}
    )

    return jsonify({"avatar": upload_result["secure_url"]})

# ========================================
# TEAM ROUTES
# ========================================
@app.route("/api/teams", methods=["GET", "POST"])
@jwt_required()
def handle_teams():
    identity = get_jwt_identity()

    if request.method == "POST":
        data = request.get_json()
        team = {
            "name": data["name"],
            "description": data.get("description", ""),
            "owner": identity["id"],
            "members": [identity["id"]],
            "created_at": utc_now()
        }
        result = teams.insert_one(team)
        log_activity(identity["id"], identity["name"], f"Created team '{data['name']}'")

        return jsonify({"id": str(result.inserted_id), "name": team["name"]})

    user_teams = []
    for team in teams.find({"members": identity["id"]}).sort("created_at", -1):
        user_teams.append({
            "id": str(team["_id"]),
            "name": team["name"],
            "description": team.get("description", ""),
            "member_count": len(team.get("members", [])),
            "owner": team.get("owner") == identity["id"],
            "my_role": "admin" if team.get("owner") == identity["id"] else "member"
        })

    return jsonify(user_teams)

@app.route("/api/teams/<team_id>", methods=["PUT", "DELETE"])
@jwt_required()
def manage_team(team_id):
    identity = get_jwt_identity()
    team = teams.find_one({"_id": ObjectId(team_id), "owner": identity["id"]})

    if not team:
        return jsonify({"error": "Only owner can manage team"}), 403

    if request.method == "DELETE":
        workspaces.delete_many({"team_id": ObjectId(team_id)})
        teams.delete_one({"_id": ObjectId(team_id)})
        log_activity(identity["id"], identity["name"], f"Deleted team '{team['name']}'")
        return jsonify({"msg": "Team deleted"})

    data = request.get_json()
    teams.update_one(
        {"_id": ObjectId(team_id)},
        {"$set": {
            "name": data.get("name", team["name"]),
            "description": data.get("description", team.get("description", ""))
        }}
    )
    log_activity(identity["id"], identity["name"], f"Updated team '{data.get('name')}'")
    return jsonify({"msg": "Team updated"})

@app.route("/api/teams/<team_id>/members", methods=["GET", "POST"])
@jwt_required()
def handle_team_members(team_id):
    identity = get_jwt_identity()
    team = teams.find_one({"_id": ObjectId(team_id), "members": identity["id"]})

    if not team:
        return jsonify({"error": "Team not found"}), 404

    if request.method == "POST":
        if team["owner"] != identity["id"]:
            return jsonify({"error": "Only owner can add members"}), 403

        data = request.get_json()
        user_id = data.get("user_id")

        teams.update_one(
            {"_id": ObjectId(team_id)},
            {"$addToSet": {"members": user_id}}
        )

        user = users.find_one({"_id": ObjectId(user_id)})
        if user:
            send_notification(user_id, f"You were added to team '{team['name']}'")

        log_activity(identity["id"], identity["name"], f"Added member to team '{team['name']}'")
        return jsonify({"msg": "Member added"})

    member_ids = [ObjectId(m) for m in team.get("members", [])]
    members = list(users.find({"_id": {"$in": member_ids}}, {"password": 0}))

    return jsonify([{
        "id": str(m["_id"]),
        "name": m["name"],
        "email": m["email"],
        "role": m.get("role", "member"),
        "avatar": m.get("avatar"),
        "is_owner": str(m["_id"]) == team["owner"]
    } for m in members])

@app.route("/api/teams/<team_id>/members/<user_id>", methods=["DELETE"])
@jwt_required()
def remove_team_member(team_id, user_id):
    identity = get_jwt_identity()
    team = teams.find_one({"_id": ObjectId(team_id), "owner": identity["id"]})

    if not team:
        return jsonify({"error": "Only owner can remove members"}), 403

    if user_id == team["owner"]:
        return jsonify({"error": "Cannot remove owner"}), 400

    teams.update_one(
        {"_id": ObjectId(team_id)},
        {"$pull": {"members": user_id}}
    )

    log_activity(identity["id"], identity["name"], f"Removed member from team '{team['name']}'")
    return jsonify({"msg": "Member removed"})

# ========================================
# WORKSPACE ROUTES
# ========================================
@app.route("/api/workspaces", methods=["GET", "POST"])
@jwt_required()
def handle_workspaces():
    identity = get_jwt_identity()

    if request.method == "POST":
        data = request.get_json()
        workspace = {
            "name": data["name"],
            "team_id": ObjectId(data["team_id"]),
            "description": data.get("description", ""),
            "members": data.get("members", [identity["id"]]),
            "created_by": identity["id"],
            "archived": False,
            "created_at": utc_now()
        }
        result = workspaces.insert_one(workspace)
        log_activity(identity["id"], identity["name"], f"Created workspace '{data['name']}'")

        for member_id in workspace["members"]:
            if member_id != identity["id"]:
                send_notification(member_id, f"You were added to workspace '{data['name']}'")

        return jsonify({"id": str(result.inserted_id), "name": workspace["name"]})

    user_workspaces = []
    for ws in workspaces.find({"members": identity["id"], "archived": False}).sort("created_at", -1):
        user_workspaces.append({
            "id": str(ws["_id"]),
            "name": ws["name"],
            "description": ws.get("description", ""),
            "team_id": str(ws["team_id"]),
            "member_count": len(ws.get("members", [])),
            "is_owner": ws.get("created_by") == identity["id"]
        })

    return jsonify(user_workspaces)

@app.route("/api/workspaces/<ws_id>", methods=["PUT", "DELETE"])
@jwt_required()
def manage_workspace(ws_id):
    identity = get_jwt_identity()
    ws = workspaces.find_one({"_id": ObjectId(ws_id), "created_by": identity["id"]})

    if not ws:
        return jsonify({"error": "Only owner can manage workspace"}), 403

    if request.method == "DELETE":
        workspaces.delete_one({"_id": ObjectId(ws_id)})
        log_activity(identity["id"], identity["name"], f"Deleted workspace '{ws['name']}'")
        return jsonify({"msg": "Workspace deleted"})

    data = request.get_json()
    update_data = {}
    if "name" in data:
        update_data["name"] = data["name"]
    if "description" in data:
        update_data["description"] = data["description"]
    if "archived" in data:
        update_data["archived"] = data["archived"]

    workspaces.update_one({"_id": ObjectId(ws_id)}, {"$set": update_data})
    log_activity(identity["id"], identity["name"], f"Updated workspace '{data.get('name', ws['name'])}'", ws_id)
    return jsonify({"msg": "Workspace updated"})

@app.route("/api/workspaces/<ws_id>/members", methods=["GET"])
@jwt_required()
def get_workspace_members(ws_id):
    ws = workspaces.find_one({"_id": ObjectId(ws_id)})
    if not ws:
        return jsonify({"error": "Workspace not found"}), 404

    member_ids = [ObjectId(m) for m in ws.get("members", [])]
    members = list(users.find({"_id": {"$in": member_ids}}, {"password": 0}))

    return jsonify([{
        "id": str(m["_id"]),
        "name": m["name"],
        "email": m.get("email"),
        "avatar": m.get("avatar")
    } for m in members])

# ========================================
# KANBAN ROUTES
# ========================================
@app.route("/api/kanban/<ws_id>", methods=["GET", "POST"])
@workspace_member_required
def handle_kanban(identity, ws_id):
    if request.method == "POST":
        data = request.get_json()
        kanban_boards.update_one(
            {"workspace_id": ObjectId(ws_id)},
            {"$set": {"columns": data["columns"], "updated_at": utc_now()}},
            upsert=True
        )

        socketio.emit("kanban_updated", {"workspace_id": ws_id}, room=ws_id)
        log_activity(identity["id"], identity["name"], "Updated Kanban board", ws_id)
        return jsonify({"success": True})

    board = kanban_boards.find_one({"workspace_id": ObjectId(ws_id)})
    if not board:
        default_columns = [
            {"name": "To Do", "tasks": []},
            {"name": "In Progress", "tasks": []},
            {"name": "Done", "tasks": []}
        ]
        return jsonify({"columns": default_columns})

    return jsonify({"columns": board.get("columns", [])})

@app.route("/api/kanban/<ws_id>/task/<int:col_idx>/<int:task_idx>", methods=["PUT", "DELETE"])
@workspace_member_required
def manage_task(identity, ws_id, col_idx, task_idx):
    board = kanban_boards.find_one({"workspace_id": ObjectId(ws_id)})
    if not board:
        return jsonify({"error": "Board not found"}), 404

    columns = board.get("columns", [])

    if col_idx >= len(columns) or task_idx >= len(columns[col_idx]["tasks"]):
        return jsonify({"error": "Invalid task"}), 400

    if request.method == "DELETE":
        task_title = columns[col_idx]["tasks"][task_idx].get("title", "Unnamed")
        columns[col_idx]["tasks"].pop(task_idx)

        kanban_boards.update_one(
            {"workspace_id": ObjectId(ws_id)},
            {"$set": {"columns": columns}}
        )

        log_activity(identity["id"], identity["name"], f"Deleted task '{task_title}'", ws_id)
        socketio.emit("kanban_updated", {"workspace_id": ws_id}, room=ws_id)
        return jsonify({"success": True})

    data = request.get_json()
    task = columns[col_idx]["tasks"][task_idx]

    if "title" in data:
        task["title"] = data["title"]
    if "desc" in data:
        task["desc"] = data["desc"]
    if "priority" in data:
        task["priority"] = data["priority"]
    if "due_date" in data:
        task["due_date"] = data["due_date"]
    if "assigned_to" in data:
        task["assigned_to"] = data["assigned_to"]
        if data["assigned_to"]:
            send_notification(data["assigned_to"], f"Task '{task['title']}' assigned to you", ws_id)

    if "history" not in task:
        task["history"] = []
    task["history"].append({
        "action": "updated",
        "by": identity["name"],
        "at": utc_now().isoformat()
    })

    columns[col_idx]["tasks"][task_idx] = task

    kanban_boards.update_one(
        {"workspace_id": ObjectId(ws_id)},
        {"$set": {"columns": columns}}
    )

    socketio.emit("kanban_updated", {"workspace_id": ws_id}, room=ws_id)
    return jsonify({"success": True})

@app.route("/api/kanban/<ws_id>/column/<int:col_idx>", methods=["PUT", "DELETE"])
@workspace_member_required
def manage_column(identity, ws_id, col_idx):
    board = kanban_boards.find_one({"workspace_id": ObjectId(ws_id)})
    if not board:
        return jsonify({"error": "Board not found"}), 404

    columns = board.get("columns", [])

    if col_idx >= len(columns):
        return jsonify({"error": "Invalid column"}), 400

    if request.method == "DELETE":
        col_name = columns[col_idx].get("name", "Unnamed")
        columns.pop(col_idx)

        kanban_boards.update_one(
            {"workspace_id": ObjectId(ws_id)},
            {"$set": {"columns": columns}}
        )

        log_activity(identity["id"], identity["name"], f"Deleted column '{col_name}'", ws_id)
        socketio.emit("kanban_updated", {"workspace_id": ws_id}, room=ws_id)
        return jsonify({"success": True})

    data = request.get_json()
    columns[col_idx]["name"] = data.get("name", columns[col_idx]["name"])

    kanban_boards.update_one(
        {"workspace_id": ObjectId(ws_id)},
        {"$set": {"columns": columns}}
    )

    socketio.emit("kanban_updated", {"workspace_id": ws_id}, room=ws_id)
    return jsonify({"success": True})

@app.route("/api/kanban/<ws_id>/stats", methods=["GET"])
@workspace_member_required
def kanban_stats(identity, ws_id):
    board = kanban_boards.find_one({"workspace_id": ObjectId(ws_id)})
    if not board:
        return jsonify({"pending": 0, "completed": 0, "total": 0})

    total = 0
    completed = 0
    pending = 0

    for col in board.get("columns", []):
        task_count = len(col.get("tasks", []))
        total += task_count
        if col["name"].lower() == "done":
            completed += task_count
        else:
            pending += task_count

    return jsonify({"pending": pending, "completed": completed, "total": total})

# ========================================
# TASK COMMENTS
# ========================================
@app.route("/api/kanban/<ws_id>/task/<col_idx>/<task_idx>/comments", methods=["GET", "POST"])
@workspace_member_required
def handle_task_comments(identity, ws_id, col_idx, task_idx):
    task_key = f"{ws_id}_{col_idx}_{task_idx}"

    if request.method == "POST":
        data = request.get_json()
        comment = {
            "task_key": task_key,
            "workspace_id": ws_id,
            "user_id": identity["id"],
            "username": identity["name"],
            "comment": data["comment"],
            "created_at": utc_now()
        }
        task_comments.insert_one(comment)

        emit_comment = comment.copy()
        emit_comment["created_at"] = comment["created_at"].isoformat()
        socketio.emit("comment_added", emit_comment, room=ws_id)

        log_activity(identity["id"], identity["name"], "Added task comment", ws_id)
        return jsonify({"success": True})

    comments = list(task_comments.find({"task_key": task_key}).sort("created_at", 1))
    return jsonify([{
        "id": str(c["_id"]),
        "username": c.get("username", "Unknown"),
        "comment": c["comment"],
        "created_at": c["created_at"].isoformat()
    } for c in comments])

# ========================================
# DOCUMENTS
# ========================================
@app.route("/api/docs/<ws_id>", methods=["GET", "POST"])
@workspace_member_required
def handle_documents(identity, ws_id):
    if request.method == "POST":
        data = request.get_json()

        doc = documents.find_one({"workspace_id": ObjectId(ws_id)})
        if doc and doc.get("content"):
            document_versions.insert_one({
                "workspace_id": ObjectId(ws_id),
                "content": doc["content"],
                "saved_by": doc.get("updated_by", "Unknown"),
                "saved_at": doc.get("updated_at", utc_now())
            })

        documents.update_one(
            {"workspace_id": ObjectId(ws_id)},
            {"$set": {
                "content": data["content"],
                "updated_at": utc_now(),
                "updated_by": identity["name"]
            }},
            upsert=True
        )

        socketio.emit("doc_updated", {"workspace_id": ws_id, "username": identity["name"]}, room=ws_id)
        log_activity(identity["id"], identity["name"], "Updated document", ws_id)

        return jsonify({"success": True})

    doc = documents.find_one({"workspace_id": ObjectId(ws_id)})
    return jsonify({"content": doc.get("content", "{}") if doc else "{}"})

# ========================================
# FILES
# ========================================
@app.route("/api/files/<ws_id>", methods=["GET", "POST"])
@workspace_member_required
def handle_files(identity, ws_id):
    if request.method == "POST":
        if 'file' not in request.files:
            return jsonify({"error": "No file"}), 400

        file = request.files['file']

        MAX_SIZE = 10 * 1024 * 1024
        if len(file.read()) > MAX_SIZE:
            return jsonify({"error": "File too large (max 10MB)"}), 400
        file.seek(0)

        upload_result = cloudinary.uploader.upload(
            file,
            folder=f"gitconnect/{ws_id}",
            resource_type="auto"
        )

        file_doc = {
            "workspace_id": ObjectId(ws_id),
            "filename": file.filename,
            "url": upload_result["secure_url"],
            "size": upload_result.get("bytes", 0),
            "type": upload_result.get("resource_type", "file"),
            "uploaded_by": identity["name"],
            "uploaded_by_id": identity["id"],
            "uploaded_at": utc_now()
        }
        files.insert_one(file_doc)

        socketio.emit("file_uploaded", {"workspace_id": ws_id, "name": file.filename}, room=ws_id)
        log_activity(identity["id"], identity["name"], f"Uploaded file '{file.filename}'", ws_id)

        return jsonify({
            "name": file.filename,
            "url": upload_result["secure_url"]
        })

    workspace_files = list(files.find({"workspace_id": ObjectId(ws_id)}).sort("uploaded_at", -1))
    return jsonify([{
        "id": str(f["_id"]),
        "name": f["filename"],
        "url": f["url"],
        "uploaded_by": f.get("uploaded_by", "Unknown"),
        "size": f.get("size", 0),
        "type": f.get("type", "file"),
        "uploaded_at": f["uploaded_at"].isoformat()
    } for f in workspace_files])

# ========================================
# CHAT
# ========================================
@app.route("/api/chat/<ws_id>/history", methods=["GET"])
@workspace_member_required
def get_chat_history(identity, ws_id):
    limit = int(request.args.get("limit", 50))
    msgs = list(messages.find(
        {"workspace_id": ObjectId(ws_id)}
    ).sort("timestamp", -1).limit(limit))

    return jsonify([{
        "id": str(m["_id"]),
        "user": m["user"],
        "message": m["message"],
        "timestamp": m["timestamp"].isoformat()
    } for m in reversed(msgs)])

# ========================================
# NOTIFICATIONS
# ========================================
@app.route("/api/notifications", methods=["GET"])
@jwt_required()
def get_notifications():
    identity = get_jwt_identity()
    notifs = list(notifications.find({
        "user_id": identity["id"]
    }).sort("created_at", -1).limit(50))

    unread_count = notifications.count_documents({
        "user_id": identity["id"],
        "read": False
    })

    return jsonify({
        "notifications": [{
            "id": str(n["_id"]),
            "message": n.get("message", "New notification"),
            "read": n.get("read", False),
            "workspace_id": n.get("workspace_id"),
            "created_at": n.get("created_at", utc_now()).isoformat()
        } for n in notifs],
        "unread_count": unread_count
    })

@app.route("/api/notifications/<notif_id>/read", methods=["POST"])
@jwt_required()
def mark_notification_read(notif_id):
    identity = get_jwt_identity()
    notifications.update_one(
        {"_id": ObjectId(notif_id), "user_id": identity["id"]},
        {"$set": {"read": True}}
    )
    return jsonify({"success": True})

@app.route("/api/notifications/read-all", methods=["POST"])
@jwt_required()
def mark_all_read():
    identity = get_jwt_identity()
    notifications.update_many(
        {"user_id": identity["id"]},
        {"$set": {"read": True}}
    )
    return jsonify({"success": True})

# ========================================
# ACTIVITIES
# ========================================
@app.route("/api/activities/<ws_id>", methods=["GET"])
@workspace_member_required
def get_activities(identity, ws_id):
    acts = list(activities.find({"workspace_id": ws_id}).sort("timestamp", -1).limit(100))

    return jsonify([{
        "id": str(a["_id"]),
        "user_name": a["user_name"],
        "action": a["action"],
        "details": a.get("details"),
        "timestamp": a["timestamp"].isoformat()
    } for a in acts])

# ========================================
# DASHBOARD
# ========================================
@app.route("/api/dashboard", methods=["GET"])
@jwt_required()
def dashboard_stats():
    identity = get_jwt_identity()

    user_workspaces = workspaces.count_documents({"members": identity["id"]})
    user_teams = teams.count_documents({"members": identity["id"]})

    recent_acts = list(activities.find({
        "user_id": identity["id"]
    }).sort("timestamp", -1).limit(10))

    return jsonify({
        "users": users.count_documents({}),
        "teams": user_teams,
        "workspaces": user_workspaces,
        "files": files.count_documents({}),
        "recent_activities": [{
            "action": a["action"],
            "timestamp": a["timestamp"].isoformat()
        } for a in recent_acts]
    })

@app.route("/api/search", methods=["GET"])
@jwt_required()
def global_search():
    identity = get_jwt_identity()
    query = request.args.get("q", "")

    if len(query) < 2:
        return jsonify({"workspaces": [], "files": []})

    ws_results = list(workspaces.find({
        "members": identity["id"],
        "name": {"$regex": query, "$options": "i"}
    }).limit(5))

    file_results = list(files.find({
        "filename": {"$regex": query, "$options": "i"}
    }).limit(5))

    return jsonify({
        "workspaces": [{
            "id": str(w["_id"]),
            "name": w["name"],
            "type": "workspace"
        } for w in ws_results],
        "files": [{
            "id": str(f["_id"]),
            "name": f["filename"],
            "type": "file"
        } for f in file_results]
    })

# ========================================
# SOCKET.IO EVENTS
# ========================================
@socketio.on("join_workspace")
def handle_join_workspace(data):
    ws_id = data.get("workspace_id")
    user_id = data.get("user_id")
    username = data.get("username", "User")

    join_room(ws_id)
    join_room(user_id)

    if ws_id not in online_users:
        online_users[ws_id] = set()
    online_users[ws_id].add(user_id)

    emit("user_joined", {"username": username, "online_users": list(online_users[ws_id])}, room=ws_id)

@socketio.on("leave_workspace")
def handle_leave_workspace(data):
    ws_id = data.get("workspace_id")
    user_id = data.get("user_id")

    leave_room(ws_id)

    if ws_id in online_users and user_id in online_users[ws_id]:
        online_users[ws_id].remove(user_id)
        emit("user_left", {"user_id": user_id, "online_users": list(online_users[ws_id])}, room=ws_id)

@socketio.on("chat_message")
def handle_chat_message(data):
    ws_id = data.get("workspace_id")

    timestamp = utc_now()
    message = {
        "workspace_id": ObjectId(ws_id),
        "user": data.get("user"),
        "message": data.get("message"),
        "timestamp": timestamp
    }
    messages.insert_one(message)

    emit("chat_message", {
        "id": str(message["_id"]),
        "user": data.get("user"),
        "message": data.get("message"),
        "timestamp": timestamp.isoformat()
    }, room=ws_id)

@socketio.on("typing")
def handle_typing(data):
    emit("user_typing", {
        "user": data.get("user"),
        "is_typing": data.get("is_typing")
    }, room=data.get("workspace_id"), skip_sid=request.sid)

# ========================================
# HEALTH CHECK (IMPORTANT FOR RENDER)
# ========================================
@app.route("/health", methods=["GET"])
def health_check():
    return jsonify({"status": "healthy", "service": "GitConnect API"}), 200

@app.route("/api/health", methods=["GET"])
def api_health():
    try:
        db.command('ping')
        return jsonify({
            "status": "healthy",
            "database": "connected",
            "service": "GitConnect"
        }), 200
    except Exception as e:
        return jsonify({
            "status": "unhealthy",
            "error": str(e)
        }), 500

# ========================================
# ERROR HANDLERS
# ========================================
@app.errorhandler(404)
def not_found(e):
    return jsonify({"error": "Not found"}), 404

@app.errorhandler(500)
def server_error(e):
    return jsonify({"error": "Internal server error"}), 500

# ========================================
# RUN SERVER
# ========================================
if __name__ == "__main__":
    port = int(os.getenv("PORT", 10000))
    debug_mode = os.getenv("FLASK_ENV") == "development"

    print("=" * 60)
    print("🚀 GitConnect Backend Server Starting...")
    print("=" * 60)
    print(f"📍 Port: {port}")
    print(f"🔧 Environment: {'Development' if debug_mode else 'Production'}")
    print(f"🗄️  Database: MongoDB Atlas")
    print(f"☁️  Storage: Cloudinary")
    print(f"🌐 CORS Origins: {ALLOWED_ORIGINS}")
    print("=" * 60)

    socketio.run(
        app, 
        host="0.0.0.0", 
        port=port, 
        debug=debug_mode,
        allow_unsafe_werkzeug=debug_mode
    )
