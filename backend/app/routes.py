import base64
import binascii
import math
import re
import secrets
from werkzeug.exceptions import HTTPException
from datetime import datetime, timedelta, date, timezone
from functools import wraps
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit
import uuid

from flask import Blueprint, abort, current_app, g, jsonify, render_template, request, send_from_directory, url_for
import jwt
from PIL import Image, UnidentifiedImageError
from sqlalchemy import and_, func
from sqlalchemy.exc import IntegrityError

from . import limiter
from .extensions import bcrypt, db
from .models import AIInteractionFeedback, Animal, Despesa, Estoque, NewsArticle, Plantio, Produtor, Promotion, User, UserActivityLog, utc_now


main_bp = Blueprint('main', __name__)
PROMOTION_IMAGE_NAME = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\.jpg")
ACTIVITY_TYPES = frozenset({
    "admin_delete_produtor",
    "admin_edit_produtor_form",
    "admin_load_all_produtores",
    "check_backend_status",
    "delete_animal",
    "delete_despesa",
    "delete_estoque",
    "delete_news_article",
    "delete_plantio",
    "display_news_articles",
    "edit_animal_form",
    "edit_despesa_form",
    "edit_estoque_form",
    "edit_plantio_form",
    "load_metrics_page",
    "logout",
    "no_producer_profile",
    "view_admin_dashboard",
    "view_admin_page",
    "view_dashboard_initial",
    "view_home_page",
    "view_news_analysis",
    "view_page",
    "view_premium_page",
    "view_producer_profile",
    "view_profile_page",
    "view_promotions",
})
FEEDBACK_INTERACTION_TYPES = frozenset({"news_analysis", "soil_analysis"})
ACTIVITY_DETAILS_MAX_LENGTH = 500
FEEDBACK_COMMENT_MAX_LENGTH = 2_000


# NOVO: Define um blueprint secundário ou rota para servir arquivos de promoções
# Isso garante que imagens salvas em 'static/uploads/promotions' sejam servidas
# via URL como '/static/uploads/promotions/nome_do_arquivo.ext'
@main_bp.route('/static/uploads/promotions/<filename>')
def uploaded_file(filename):
    if not PROMOTION_IMAGE_NAME.fullmatch(filename):
        abort(404)
    if Promotion.query.filter_by(image_url=url_for("main.uploaded_file", filename=filename)).first() is None:
        abort(404)
    return send_from_directory(Path(current_app.instance_path) / "promotions", filename, mimetype="image/jpeg")


def json_object():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400, description="Envie um objeto JSON válido.")
    return data


def valid_email(value):
    return (
        isinstance(value, str) and len(value) <= 120
        and len(value.split("@")) == 2 and all(value.split("@"))
        and not any(char.isspace() for char in value)
    )


def valid_password(value, minimum):
    if not isinstance(value, str):
        return False
    try:
        return minimum <= len(value.encode("utf-8")) <= 72
    except UnicodeEncodeError:
        return False


def finite_number(value):
    number = float(value)
    if isinstance(value, bool) or not math.isfinite(number) or number < 0:
        raise ValueError("Número fora do intervalo.")
    return number


@main_bp.errorhandler(HTTPException)
def api_http_error(error):
    return jsonify({"error": error.description}), error.code


def demo_only():
    if not current_app.config["DEMO_MODE"]:
        abort(503, description="Essa funcionalidade está disponível na demonstração local.")


def demo_image(encoded):
    if not isinstance(encoded, str):
        raise ValueError("Formato da imagem inválido.")
    decoded = base64.b64decode(encoded.split(",")[-1], validate=True)
    if len(decoded) > 4 * 1024 * 1024:
        raise ValueError("Imagem muito grande.")
    with Image.open(BytesIO(decoded), formats=["JPEG", "PNG", "WEBP"]) as im:
        if im.width * im.height > 12_000_000:
            raise ValueError("Dimensões da imagem acima do limite.")
        im.load()
        return im.convert("RGB")


# --- DECORADOR DE AUTENTICAÇÃO JWT ---
def token_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        scheme, _, token = request.headers.get("Authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not token:
            return jsonify({"message": "Token de autenticação ausente."}), 401

        try:
            data = jwt.decode(
                token, current_app.config["SECRET_KEY"], algorithms=["HS256"],
                options={"require": ["exp", "user_id"]},
            )
            if type(data["user_id"]) is not int:
                raise jwt.InvalidTokenError("Identificador inválido.")

            current_user = db.session.get(User, data['user_id'])
            if not current_user:
                return jsonify({'message': 'Utilizador do token não encontrado!'}), 401

            # ATUALIZAÇÃO: Atualiza o last_activity_at do usuário logado
            current_user.last_activity_at = utc_now()
            db.session.commit()

            kwargs['current_user_id'] = current_user.id
            kwargs['current_user'] = current_user

        except jwt.ExpiredSignatureError:
            return jsonify({'message': 'Token de autenticação expirado!'}), 401
        except jwt.InvalidTokenError:
            return jsonify({'message': 'Token de autenticação inválido!'}), 401

        try:
            return f(*args, **kwargs)
        except (ValueError, TypeError, KeyError, OverflowError):
            db.session.rollback()
            return jsonify({"error": "Confira o formato e o valor dos campos informados."}), 400

    return decorated


# --- Decorador para exigir status Premium ---
def premium_required(f):
    @wraps(f)
    @token_required
    def decorated_function(*args, **kwargs):
        current_user = kwargs.get('current_user')
        if not current_user or not current_user.is_premium:
            return jsonify({"error": "Acesso negado. Esta funcionalidade requer uma assinatura Premium."}), 403
        return f(*args, **kwargs)

    return decorated_function


# --- Decorador para exigir status de Administrador ---
def admin_required(f):
    @wraps(f)
    @token_required
    def decorated_function(*args, **kwargs):
        current_user = kwargs.get('current_user')
        if not current_user or not current_user.is_admin:
            return jsonify({"error": "Acesso negado. Esta funcionalidade é exclusiva para administradores."}), 403
        return f(*args, **kwargs)

    return decorated_function


# --- ROTAS PÚBLICAS ---

@main_bp.route('/')
def home():
    g.csp_nonce = secrets.token_urlsafe(24)
    return render_template('index.html', csp_nonce=g.csp_nonce)


@main_bp.route('/status')
def status():
    return jsonify({"status": "online", "version": "0.1.0-demo"})


# --- ROTAS DE AUTENTICAÇÃO COM EMAIL E PALAVRA-PASSE ---

@main_bp.route('/api/register', methods=['POST'])
@limiter.limit("5 per minute; 100 per day")
def register():
    data = json_object()

    if not data or not data.get('email') or not data.get('password') or not data.get('name'):
        return jsonify({"error": "Nome, email e palavra-passe são obrigatórios"}), 400

    email = data["email"]
    password = data["password"]
    name = data["name"]
    if not valid_email(email) or not valid_password(password, 10):
        return jsonify({"error": "Informe um e-mail válido e uma senha de 10 a 72 bytes."}), 400
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 120:
        return jsonify({"error": "Informe um nome válido de até 120 caracteres."}), 400
    email = email.lower()

    if User.query.filter_by(email=email).first():
        return jsonify({"error": "Email já registado"}), 409

    hashed_password = bcrypt.generate_password_hash(password).decode('utf-8')
    new_user = User(email=email, password_hash=hashed_password, is_premium=False, is_admin=False,
                    last_activity_at=utc_now())

    try:
        db.session.add(new_user)
        db.session.commit()
        token_payload = {
            'user_id': new_user.id,
            'exp': datetime.now(timezone.utc) + timedelta(hours=8)
        }
        secret_key = current_app.config["SECRET_KEY"]
        jwt_token = jwt.encode(token_payload, secret_key, algorithm='HS256')

        try:
            new_activity = UserActivityLog(user_id=new_user.id, activity_type='register',
                                           details='Cadastro concluído.')
            db.session.add(new_activity)
            db.session.commit()
        except Exception as e:
            current_app.logger.exception("Erro ao registar log de registo.")
            db.session.rollback()

        return jsonify({
            "message": "Utilizador registado com sucesso e sessão iniciada!",
            "token": jwt_token,
            "user_id": new_user.id,
            "user_email": new_user.email,
            "user_name": name,
            "is_premium": new_user.is_premium,
            "is_admin": new_user.is_admin
        }), 201
    except IntegrityError:
        db.session.rollback()
        return jsonify({"error": "E-mail já cadastrado."}), 409


@main_bp.route('/api/login', methods=['POST'])
@limiter.limit("10 per minute; 300 per day")
def login():
    data = json_object()

    if not data or not data.get('email') or not data.get('password'):
        return jsonify({"error": "Email e palavra-passe são obrigatórios"}), 400

    email = data['email']
    password = data["password"]
    if not valid_email(email) or not valid_password(password, 1):
        return jsonify({"error": "E-mail ou senha inválidos."}), 401
    email = email.lower()

    user = User.query.filter_by(email=email).first()

    if not user or not bcrypt.check_password_hash(user.password_hash, password):
        return jsonify({"error": "Email ou palavra-passe inválidos"}), 401

    token_payload = {
        'user_id': user.id,
        'exp': datetime.now(timezone.utc) + timedelta(hours=8)
    }
    secret_key = current_app.config["SECRET_KEY"]
    token = jwt.encode(token_payload, secret_key, algorithm='HS256')

    try:
        user.last_activity_at = utc_now()
        new_activity = UserActivityLog(user_id=user.id, activity_type='login',
                                       details='Sessão iniciada com email/palavra-passe.')
        db.session.add(new_activity)
        db.session.commit()
    except Exception as e:
        current_app.logger.exception("Erro ao registar log de login ou atualizar last_activity_at.")
        db.session.rollback()

    # Retorna também o nome do usuário, que é útil no frontend
    produtor = Produtor.query.filter_by(user_id=user.id).first()
    user_name = produtor.nome if produtor else user.email

    return jsonify({
        "message": "Sessão iniciada com sucesso!",
        "token": token,
        "user_id": user.id,
        "user_email": user.email,
        "user_name": user_name,
        "is_premium": user.is_premium,
        "is_admin": user.is_admin
    }), 200


# =========================================================
# --- NOVAS ROTAS PARA INTEGRAÇÃO COM MERCADO PAGO ---
# =========================================================

@main_bp.route('/api/mercadopago/create_subscription', methods=['POST'])
@token_required
def create_subscription(current_user_id, current_user):
    return jsonify({"error": "A demonstração funciona sem cobrança."}), 503


@main_bp.route('/api/produtores', methods=['GET'])
@token_required
def get_produtores(current_user_id, current_user):
    """
    Retorna os produtores associados ao usuário logado.
    Se o usuário for admin, retorna todos os produtores no sistema.
    """
    if current_user.is_admin:
        # Se for admin, retorna todos os produtores
        produtores = Produtor.query.all()
    else:
        # Se não for admin, retorna apenas os produtores associados a este user_id
        # Idealmente, para o fluxo de "um produtor por usuário", haveria apenas um.
        produtores = Produtor.query.filter_by(user_id=current_user_id).all()

    produtores_data = []
    for produtor in produtores:
        produtores_data.append({
            'id': produtor.id,
            'nome': produtor.nome,
            'email': produtor.email,
            'telefone': produtor.telefone,
            'propriedade': produtor.propriedade,
            'data_cadastro': produtor.data_cadastro.isoformat(),
            'user_id': produtor.user_id,
            'region': produtor.region,
            'property_type': produtor.property_type,
            'main_culture': produtor.main_culture
        })
    return jsonify(produtores_data)


@main_bp.route('/api/produtores/<int:produtor_id>', methods=['GET'])
@token_required
def get_produtor(produtor_id, current_user_id, current_user):
    """
    Retorna um produtor específico.
    Um usuário normal só pode ver o seu próprio produtor. Um admin pode ver qualquer um.
    """
    if current_user.is_admin:
        produtor = db.get_or_404(Produtor, produtor_id)
    else:
        produtor = Produtor.query.filter_by(id=produtor_id, user_id=current_user_id).first_or_404()

    return jsonify({
        'id': produtor.id,
        'nome': produtor.nome,
        'email': produtor.email,
        'telefone': produtor.telefone,
        'propriedade': produtor.propriedade,
        'data_cadastro': produtor.data_cadastro.isoformat(),
        'user_id': produtor.user_id,
        'region': produtor.region,
        'property_type': produtor.property_type,
        'main_culture': produtor.main_culture
    })


@main_bp.route('/api/produtores', methods=['POST'])
@token_required
def add_produtor(current_user_id, current_user):
    """
    Adiciona um novo produtor.
    Permite apenas um produtor por usuário normal. Admins podem adicionar múltiplos.
    """
    data = json_object()

    if not data or not data.get('nome'):  # Email não é mais obrigatório aqui, pois já vem do cadastro do User
        return jsonify({"error": "Nome é obrigatório para cadastrar produtor"}), 400

    # Verifica se o usuário já tem um produtor, a menos que seja um admin
    if not current_user.is_admin and Produtor.query.filter_by(user_id=current_user_id).first():
        return jsonify({
            "error": "Você já possui um perfil de produtor cadastrado. Edite o existente em vez de adicionar um novo."}), 409

    # Para a criação inicial, usamos o email do usuário logado
    produtor_email = current_user.email  # Usa o email do usuário do app

    new_produtor = Produtor(
        nome=data['nome'],
        email=produtor_email,  # Usa o email do usuário logado
        telefone=data.get('telefone'),
        propriedade=data.get('propriedade'),
        user_id=current_user_id,
        region=data.get('region'),
        property_type=data.get('property_type'),
        main_culture=data.get('main_culture')
    )

    try:
        db.session.add(new_produtor)
        db.session.commit()
        return jsonify({
            "message": "Produtor adicionado com sucesso!",
            "produtor": {
                'id': new_produtor.id,
                'nome': new_produtor.nome,
                'email': new_produtor.email,
                'user_id': new_produtor.user_id,
                'region': new_produtor.region,
                'property_type': new_produtor.property_type,
                'main_culture': new_produtor.main_culture
            }
        }), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": "Erro ao adicionar produtor."}), 500


@main_bp.route('/api/produtores/<int:produtor_id>', methods=['PUT'])
@token_required
def update_produtor(produtor_id, current_user_id, current_user):
    """
    Atualiza um produtor existente.
    Um usuário normal só pode atualizar o seu próprio produtor. Um admin pode atualizar qualquer um.
    """
    if current_user.is_admin:
        produtor = db.get_or_404(Produtor, produtor_id)
    else:
        produtor = Produtor.query.filter_by(id=produtor_id, user_id=current_user_id).first_or_404()

    data = json_object()

    if not data:
        return jsonify({"error": "Dados para atualização são obrigatórios"}), 400

    produtor.nome = data.get('nome', produtor.nome)
    # Não permitir que o email seja alterado aqui, pois ele está vinculado ao email do User
    # produtor.email = data.get('email', produtor.email)
    produtor.telefone = data.get('telefone', produtor.telefone)
    produtor.propriedade = data.get('propriedade', produtor.propriedade)
    produtor.region = data.get('region', produtor.region)
    produtor.property_type = data.get('property_type', produtor.property_type)
    produtor.main_culture = data.get('main_culture', produtor.main_culture)

    try:
        db.session.commit()
        return jsonify({
            "message": "Produtor atualizado com sucesso!",
            "produtor": {
                'id': produtor.id,
                'nome': produtor.nome,
                'email': produtor.email,
                'user_id': produtor.user_id,
                'region': produtor.region,
                'property_type': produtor.property_type,
                'main_culture': produtor.main_culture
            }
        }), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": "Erro ao atualizar produtor."}), 500


@main_bp.route('/api/produtores/<int:produtor_id>', methods=['DELETE'])
@token_required
def delete_produtor(produtor_id, current_user_id, current_user):
    """
    Deleta um produtor.
    Um usuário normal só pode deletar o seu próprio produtor. Um admin pode deletar qualquer um.
    """
    if current_user.is_admin:
        produtor = db.get_or_404(Produtor, produtor_id)
    else:
        produtor = Produtor.query.filter_by(id=produtor_id, user_id=current_user_id).first_or_404()

    try:
        db.session.delete(produtor)
        db.session.commit()
        return jsonify({"message": "Produtor e os seus dados associados removidos com sucesso!"}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": "Erro ao apagar produtor."}), 500


@main_bp.route('/api/user/has_producer', methods=['GET'])
@token_required
def has_producer(current_user_id, current_user):
    """
    Verifica se o usuário logado já possui um perfil de produtor cadastrado.
    """
    producer_exists = Produtor.query.filter_by(user_id=current_user_id).first() is not None
    return jsonify({"has_producer": producer_exists}), 200


# --- Rotas para Despesas ---

@main_bp.route('/api/despesas', methods=['GET'])
@token_required
def get_despesas(current_user_id, current_user):
    produtor_id = request.args.get('produtor_id', type=int)
    query = Despesa.query.filter_by(user_id=current_user_id)

    if not current_user.is_admin:
        pass

    if produtor_id:
        produtor_valido = Produtor.query.filter_by(id=produtor_id, user_id=current_user_id).first()
        if not produtor_valido and not current_user.is_admin:
            return jsonify({"error": "Produtor não encontrado ou não pertence ao utilizador com sessão iniciada"}), 404
        if current_user.is_admin:
            query = query.filter_by(produtor_id=produtor_id)
        else:
            query = query.filter_by(produtor_id=produtor_id)

    despesas = query.all()
    despesas_data = []
    for despesa in despesas:
        despesas_data.append({
            'id': despesa.id,
            'descricao': despesa.descricao,
            'valor': despesa.valor,
            'data': despesa.data.isoformat(),
            'categoria': despesa.categoria,
            'produtor_id': despesa.produtor_id,
            'user_id': despesa.user_id
        })
    return jsonify(despesas_data)


@main_bp.route('/api/despesas/<int:despesa_id>', methods=['GET'])
@token_required
def get_despesa(despesa_id, current_user_id, current_user):
    if current_user.is_admin:
        despesa = db.get_or_404(Despesa, despesa_id)
    else:
        despesa = Despesa.query.filter_by(id=despesa_id, user_id=current_user_id).first_or_404()

    return jsonify({
        'id': despesa.id,
        'descricao': despesa.descricao,
        'valor': despesa.valor,
        'data': despesa.data.isoformat(),
        'categoria': despesa.categoria,
        'produtor_id': despesa.produtor_id,
        'user_id': despesa.user_id
    })


@main_bp.route('/api/despesas', methods=['POST'])
@token_required
def add_despesa(current_user_id, current_user):
    data = json_object()

    if not data or not data.get('descricao') or not data.get('valor'):
        return jsonify({"error": "Descrição e valor são obrigatórios"}), 400

    produtor = Produtor.query.filter_by(user_id=current_user_id).first()
    if not produtor:
        return jsonify({
            "error": "Nenhum perfil de produtor encontrado para este usuário. Por favor, cadastre seu perfil de produtor primeiro."}), 400


    if current_user.is_admin and 'produtor_id' in data and data['produtor_id'] is not None:
        valid_prod_for_admin = db.session.get(Produtor, data['produtor_id'])
        if not valid_prod_for_admin:
            return jsonify({"error": "Produtor especificado para o admin não encontrado."}), 404
        produtor = valid_prod_for_admin

    new_despesa = Despesa(
        descricao=data['descricao'],
        valor=finite_number(data['valor']),
        produtor_id=produtor.id,
        categoria=data.get('categoria'),
        user_id=produtor.user_id
    )

    try:
        db.session.add(new_despesa)
        db.session.commit()
        return jsonify({
            "message": "Despesa adicionada com sucesso!",
            "despesa": {
                'id': new_despesa.id,
                'descricao': new_despesa.descricao,
                'valor': new_despesa.valor,
                'produtor_id': new_despesa.produtor_id,
                'user_id': new_despesa.user_id
            }
        }), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": "Erro ao adicionar despesa."}), 500


@main_bp.route('/api/despesas/<int:despesa_id>', methods=['PUT'])
@token_required
def update_despesa(despesa_id, current_user_id, current_user):
    if current_user.is_admin:
        despesa = db.get_or_404(Despesa, despesa_id)
    else:
        despesa = Despesa.query.filter_by(id=despesa_id, user_id=current_user_id).first_or_404()

    data = json_object()

    if not data:
        return jsonify({"error": "Dados para atualização são obrigatórios"}), 400

    despesa.descricao = data.get('descricao', despesa.descricao)
    despesa.valor = finite_number(data.get('valor', despesa.valor))
    despesa.categoria = data.get('categoria', despesa.categoria)

    if 'produtor_id' in data and data['produtor_id'] is not None:
        if current_user.is_admin:
            produtor = db.session.get(Produtor, data['produtor_id'])
            if not produtor:
                return jsonify({"error": "Produtor especificado não encontrado."}), 404
            despesa.produtor_id = produtor.id
            despesa.user_id = produtor.user_id
        else:
            current_user_produtor = Produtor.query.filter_by(user_id=current_user_id).first()
            if current_user_produtor and current_user_produtor.id == data['produtor_id']:
                despesa.produtor_id = data['produtor_id']
            else:
                return jsonify({"error": "Você só pode associar despesas ao seu próprio perfil de produtor."}), 403

    try:
        db.session.commit()
        return jsonify({
            "message": "Despesa atualizada com sucesso!",
            "despesa": {
                'id': despesa.id,
                'descricao': despesa.descricao,
                'valor': despesa.valor,
                'produtor_id': despesa.produtor_id,
                'user_id': despesa.user_id
            }
        }), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": "Erro ao atualizar despesa."}), 500


@main_bp.route('/api/despesas/<int:despesa_id>', methods=['DELETE'])
@token_required
def delete_despesa(despesa_id, current_user_id, current_user):
    if current_user.is_admin:
        despesa = db.get_or_404(Despesa, despesa_id)
    else:
        despesa = Despesa.query.filter_by(id=despesa_id, user_id=current_user_id).first_or_404()

    try:
        db.session.delete(despesa)
        db.session.commit()
        return jsonify({"message": "Despesa removida com sucesso!"}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": "Erro ao apagar despesa."}), 500


# --- Rotas para Estoque ---

@main_bp.route('/api/estoque', methods=['GET'])
@token_required
def get_estoque_itens(current_user_id, current_user):
    produtor_id = request.args.get('produtor_id', type=int)
    query = Estoque.query.filter_by(user_id=current_user_id)

    if not current_user.is_admin:
        pass

    if produtor_id:
        produtor_valido = Produtor.query.filter_by(id=produtor_id, user_id=current_user_id).first()
        if not produtor_valido and not current_user.is_admin:
            return jsonify({"error": "Produtor não encontrado ou não pertence ao utilizador com sessão iniciada"}), 404
        if current_user.is_admin:
            query = query.filter_by(produtor_id=produtor_id)
        else:
            current_user_produtor = Produtor.query.filter_by(user_id=current_user_id).first()
            if current_user_produtor and current_user_produtor.id == produtor_id:
                query = query.filter_by(produtor_id=produtor_id)
            else:
                return jsonify([]), 200

    estoque_itens = query.all()
    itens_data = []
    for item in estoque_itens:
        itens_data.append({
            'id': item.id,
            'item': item.item,
            'quantidade': item.quantidade,
            'unidade': item.unidade,
            'data_entrada': item.data_entrada.isoformat(),
            'localizacao': item.localizacao,
            'produtor_id': item.produtor_id,
            'user_id': item.user_id
        })
    return jsonify(itens_data)


@main_bp.route('/api/estoque/<int:item_id>', methods=['GET'])
@token_required
def get_estoque_item(item_id, current_user_id, current_user):
    if current_user.is_admin:
        item = db.get_or_404(Estoque, item_id)
    else:
        item = Estoque.query.filter_by(id=item_id, user_id=current_user_id).first_or_404()
    return jsonify({
        'id': item.id,
        'item': item.item,
        'quantidade': item.quantidade,
        'unidade': item.unidade,
        'data_entrada': item.data_entrada.isoformat(),
        'localizacao': item.localizacao,
        'produtor_id': item.produtor_id,
        'user_id': item.user_id
    })


@main_bp.route('/api/estoque', methods=['POST'])
@token_required
def add_estoque_item(current_user_id, current_user):
    data = json_object()

    if not data or not data.get('item') or not data.get('quantidade'):
        return jsonify({"error": "Nome do item e quantidade são obrigatórios"}), 400

    produtor = Produtor.query.filter_by(user_id=current_user_id).first()
    if not produtor:
        return jsonify({
            "error": "Nenhum perfil de produtor encontrado para este usuário. Por favor, cadastre seu perfil de produtor primeiro."}), 400


    if current_user.is_admin and 'produtor_id' in data and data['produtor_id'] is not None:
        valid_prod_for_admin = db.session.get(Produtor, data['produtor_id'])
        if not valid_prod_for_admin:
            return jsonify({"error": "Produtor especificado para o admin não encontrado."}), 404
        produtor = valid_prod_for_admin

    new_item = Estoque(
        item=data['item'],
        quantidade=finite_number(data['quantidade']),
        unidade=data.get('unidade'),
        data_entrada=utc_now(),
        localizacao=data.get('localizacao'),
        produtor_id=produtor.id,
        user_id=produtor.user_id
    )

    try:
        db.session.add(new_item)
        db.session.commit()
        return jsonify({
            "message": "Item de stock adicionado com sucesso!",
            "item": {
                'id': new_item.id,
                'item': new_item.item,
                'quantidade': new_item.quantidade,
                'produtor_id': new_item.produtor_id,
                'user_id': new_item.user_id
            }
        }), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": "Erro ao adicionar item de stock."}), 500


@main_bp.route('/api/estoque/<int:item_id>', methods=['PUT'])
@token_required
def update_estoque_item(item_id, current_user_id, current_user):
    if current_user.is_admin:
        item = db.get_or_404(Estoque, item_id)
    else:
        item = Estoque.query.filter_by(id=item_id, user_id=current_user_id).first_or_404()

    data = json_object()

    if not data:
        return jsonify({"error": "Dados para atualização são obrigatórios"}), 400

    item.item = data.get('item', item.item)
    item.quantidade = finite_number(data.get('quantidade', item.quantidade))
    item.unidade = data.get('unidade', item.unidade)
    item.localizacao = data.get('localizacao', item.localizacao)

    if 'produtor_id' in data and data['produtor_id'] is not None:
        if current_user.is_admin:
            produtor = db.session.get(Produtor, data['produtor_id'])
            if not produtor:
                return jsonify({"error": "Produtor especificado não encontrado."}), 404
            item.produtor_id = produtor.id
            item.user_id = produtor.user_id
        else:
            current_user_produtor = Produtor.query.filter_by(user_id=current_user_id).first()
            if current_user_produtor and current_user_produtor.id == data['produtor_id']:
                item.produtor_id = data['produtor_id']
            else:
                return jsonify(
                    {"error": "Você só pode associar itens de estoque ao seu próprio perfil de produtor."}), 403

    try:
        db.session.commit()
        return jsonify({
            "message": "Item de stock atualizado com sucesso!",
            "item": {
                'id': item.id,
                'item': item.item,
                'quantidade': item.quantidade,
                'produtor_id': item.produtor_id,
                'user_id': item.user_id
            }
        }), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": "Erro ao atualizar item de stock."}), 500


@main_bp.route('/api/estoque/<int:item_id>', methods=['DELETE'])
@token_required
def delete_estoque_item(item_id, current_user_id, current_user):
    if current_user.is_admin:
        item = db.get_or_404(Estoque, item_id)
    else:
        item = Estoque.query.filter_by(id=item_id, user_id=current_user_id).first_or_404()

    try:
        db.session.delete(item)
        db.session.commit()
        return jsonify({"message": "Item de stock removido com sucesso!"}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": "Erro ao apagar item de stock."}), 500


# --- Rotas para Plantio ---
@main_bp.route('/api/plantios', methods=['GET'])
@token_required
def get_plantios(current_user_id, current_user):
    produtor_id = request.args.get('produtor_id', type=int)
    query = Plantio.query.filter_by(user_id=current_user_id)

    if not current_user.is_admin:
        pass

    if produtor_id:
        produtor_valido = Produtor.query.filter_by(id=produtor_id, user_id=current_user_id).first()
        if not produtor_valido and not current_user.is_admin:
            return jsonify({"error": "Produtor não encontrado ou não pertence ao utilizador com sessão iniciada"}), 404
        if current_user.is_admin:
            query = query.filter_by(produtor_id=produtor_id)
        else:
            current_user_produtor = Produtor.query.filter_by(user_id=current_user_id).first()
            if current_user_produtor and current_user_produtor.id == produtor_id:
                query = query.filter_by(produtor_id=produtor_id)
            else:
                return jsonify([]), 200

    plantios = query.all()
    plantios_data = []
    for plantio in plantios:
        plantios_data.append({
            'id': plantio.id,
            'cultura': plantio.cultura,
            'area_ha': plantio.area_ha,
            'data_plantio': plantio.data_plantio.isoformat(),
            'data_colheita_prevista': plantio.data_colheita_prevista.isoformat() if plantio.data_colheita_prevista else None,
            'status': plantio.status,
            'observacoes': plantio.observacoes,
            'produtor_id': plantio.produtor_id,
            'user_id': plantio.user_id
        })
    return jsonify(plantios_data)


@main_bp.route('/api/plantios/<int:plantio_id>', methods=['GET'])
@token_required
def get_plantio(plantio_id, current_user_id, current_user):
    if current_user.is_admin:
        plantio = db.get_or_404(Plantio, plantio_id)
    else:
        plantio = Plantio.query.filter_by(id=plantio_id, user_id=current_user_id).first_or_404()
    return jsonify({
        'id': plantio.id,
        'cultura': plantio.cultura,
        'area_ha': plantio.area_ha,
        'data_plantio': plantio.data_plantio.isoformat(),
        'data_colheita_prevista': plantio.data_colheita_prevista.isoformat() if plantio.data_colheita_prevista else None,
        'status': plantio.status,
        'observacoes': plantio.observacoes,
        'produtor_id': plantio.produtor_id,
        'user_id': plantio.user_id
    })


@main_bp.route('/api/plantios', methods=['POST'])
@token_required
def add_plantio(current_user_id, current_user):
    data = json_object()

    if not data or not data.get('cultura') or not data.get('area_ha') or not data.get(
            'data_plantio'):
        return jsonify({"error": "Cultura, área e data de plantio são obrigatórios"}), 400

    produtor = Produtor.query.filter_by(user_id=current_user_id).first()
    if not produtor:
        return jsonify({
            "error": "Nenhum perfil de produtor encontrado para este usuário. Por favor, cadastre seu perfil de produtor primeiro."}), 400


    if current_user.is_admin and 'produtor_id' in data and data['produtor_id'] is not None:
        valid_prod_for_admin = db.session.get(Produtor, data['produtor_id'])
        if not valid_prod_for_admin:
            return jsonify({"error": "Produtor especificado para o admin não encontrado."}), 404
        produtor = valid_prod_for_admin

    try:
        data_plantio_dt = datetime.strptime(data['data_plantio'], '%Y-%m-%d')
        data_colheita_prevista_dt = None
        if data.get('data_colheita_prevista'):
            data_colheita_prevista_dt = datetime.strptime(data['data_colheita_prevista'], '%Y-%m-%d')
    except ValueError:
        return jsonify({"error": "Formato de data inválido. Use AAAA-MM-DD"}), 400

    new_plantio = Plantio(
        cultura=data['cultura'],
        area_ha=finite_number(data['area_ha']),
        data_plantio=data_plantio_dt,
        data_colheita_prevista=data_colheita_prevista_dt,
        status=data.get('status', 'Em Andamento'),
        observacoes=data.get('observacoes'),
        produtor_id=produtor.id,
        user_id=produtor.user_id
    )

    try:
        db.session.add(new_plantio)
        db.session.commit()
        return jsonify({
            "message": "Registo de plantio efetuado com sucesso!",
            "plantio": {
                'id': new_plantio.id,
                'cultura': new_plantio.cultura,
                'area_ha': new_plantio.area_ha,
                'produtor_id': new_plantio.produtor_id,
                'user_id': new_plantio.user_id
            }
        }), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": "Erro ao registar plantio."}), 500


@main_bp.route('/api/plantios/<int:plantio_id>', methods=['PUT'])
@token_required
def update_plantio(plantio_id, current_user_id, current_user):
    if current_user.is_admin:
        plantio = db.get_or_404(Plantio, plantio_id)
    else:
        plantio = Plantio.query.filter_by(id=plantio_id, user_id=current_user_id).first_or_404()

    data = json_object()

    if not data:
        return jsonify({"error": "Dados para atualização são obrigatórios"}), 400

    plantio.cultura = data.get('cultura', plantio.cultura)
    plantio.area_ha = finite_number(data.get('area_ha', plantio.area_ha))
    plantio.status = data.get('status', plantio.status)
    plantio.observacoes = data.get('observacoes', plantio.observacoes)

    try:
        if 'data_plantio' in data and data['data_plantio'] is not None:
            plantio.data_plantio = datetime.strptime(data['data_plantio'], '%Y-%m-%d')
        if 'data_colheita_prevista' in data and data['data_colheita_prevista'] is not None:
            plantio.data_colheita_prevista = datetime.strptime(data['data_colheita_prevista'], '%Y-%m-%d')
        elif 'data_colheita_prevista' in data and data['data_colheita_prevista'] is None:
            plantio.data_colheita_prevista = None

        if 'produtor_id' in data and data['produtor_id'] is not None:
            if current_user.is_admin:
                produtor = db.session.get(Produtor, data['produtor_id'])
                if not produtor:
                    return jsonify({"error": "Produtor especificado não encontrado."}), 404
                plantio.produtor_id = produtor.id
                plantio.user_id = produtor.user_id
            else:
                current_user_produtor = Produtor.query.filter_by(user_id=current_user_id).first()
                if current_user_produtor and current_user_produtor.id == data['produtor_id']:
                    plantio.produtor_id = data['produtor_id']
                else:
                    return jsonify({"error": "Você só pode associar plantios ao seu próprio perfil de produtor."}), 403

        db.session.commit()
        return jsonify({
            "message": "Plantio atualizado com sucesso!",
            "plantio": {
                'id': plantio.id,
                'cultura': plantio.cultura,
                'area_ha': plantio.area_ha,
                'produtor_id': plantio.produtor_id,
                'user_id': plantio.user_id
            }
        }), 200
    except ValueError:
        return jsonify({"error": "Formato de data inválido. Use AAAA-MM-DD"}), 400
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": "Erro ao atualizar plantio."}), 500


@main_bp.route('/api/plantios/<int:plantio_id>', methods=['DELETE'])
@token_required
def delete_plantio(plantio_id, current_user_id, current_user):
    if current_user.is_admin:
        plantio = db.get_or_404(Plantio, plantio_id)
    else:
        plantio = Plantio.query.filter_by(id=plantio_id, user_id=current_user_id).first_or_404()

    try:
        db.session.delete(plantio)
        db.session.commit()
        return jsonify({"message": "Registo de plantio removido com sucesso!"}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": "Erro ao apagar plantio."}), 500


# =========================================================
# --- NOVAS ROTAS PARA GESTÃO DE REBANHO (ANIMAIS) ---
# CORREÇÃO: Bloco de código movido para o nível de indentação correto.
# =========================================================

@main_bp.route('/api/animais', methods=['GET'])
@token_required
def get_animais(current_user_id, current_user):
    """
    Retorna a lista de animais associados ao produtor do usuário logado.
    Admins podem ver todos os animais.
    """
    query = Animal.query

    if current_user.is_admin:
        # Admin pode filtrar por produtor_id se fornecido
        produtor_id = request.args.get('produtor_id', type=int)
        if produtor_id:
            query = query.filter_by(produtor_id=produtor_id)
    else:
        # Usuário normal vê apenas seus animais
        produtor = Produtor.query.filter_by(user_id=current_user_id).first()
        if not produtor:
            return jsonify([])  # Retorna lista vazia se não tiver perfil de produtor
        query = query.filter_by(user_id=current_user_id)

    animais = query.order_by(Animal.identificacao).all()

    animais_data = []
    for animal in animais:
        animais_data.append({
            'id': animal.id,
            'identificacao': animal.identificacao,
            'especie': animal.especie,
            'raca': animal.raca,
            'sexo': animal.sexo,
            'data_nascimento': animal.data_nascimento.isoformat() if animal.data_nascimento else None,
            'status': animal.status,
            'observacoes': animal.observacoes,
            'produtor_id': animal.produtor_id,
            'user_id': animal.user_id
        })
    return jsonify(animais_data)


@main_bp.route('/api/animais', methods=['POST'])
@token_required
def add_animal(current_user_id, current_user):
    """
    Adiciona um novo animal ao rebanho do produtor.
    """
    data = json_object()

    if not data or not data.get('identificacao') or not data.get('especie'):
        return jsonify({"error": "Identificação e espécie do animal são obrigatórios"}), 400

    produtor = Produtor.query.filter_by(user_id=current_user_id).first()
    if not produtor:
        return jsonify(
            {"error": "Nenhum perfil de produtor encontrado. Cadastre um perfil antes de adicionar animais."}), 400


    # Admin pode especificar um produtor_id diferente
    if current_user.is_admin and 'produtor_id' in data:
        valid_prod_for_admin = db.session.get(Produtor, data['produtor_id'])
        if not valid_prod_for_admin:
            return jsonify({"error": "Produtor especificado pelo admin não foi encontrado."}), 404
        produtor = valid_prod_for_admin

    data_nascimento_dt = None
    if data.get('data_nascimento'):
        try:
            data_nascimento_dt = datetime.strptime(data['data_nascimento'], '%Y-%m-%d')
        except ValueError:
            return jsonify({"error": "Formato de data inválido. Use AAAA-MM-DD"}), 400

    new_animal = Animal(
        identificacao=data['identificacao'],
        especie=data['especie'],
        raca=data.get('raca'),
        sexo=data.get('sexo'),
        data_nascimento=data_nascimento_dt,
        status=data.get('status', 'Ativo'),
        observacoes=data.get('observacoes'),
        produtor_id=produtor.id,
        user_id=produtor.user_id
    )

    try:
        db.session.add(new_animal)
        db.session.commit()
        return jsonify({
            "message": "Animal adicionado ao rebanho com sucesso!",
            "animal": {
                'id': new_animal.id,
                'identificacao': new_animal.identificacao
            }
        }), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": "Erro ao adicionar animal."}), 500


@main_bp.route('/api/animais/<int:animal_id>', methods=['PUT'])
@token_required
def update_animal(animal_id, current_user_id, current_user):
    """
    Atualiza os dados de um animal existente.
    """
    if current_user.is_admin:
        animal = db.get_or_404(Animal, animal_id)
    else:
        animal = Animal.query.filter_by(id=animal_id, user_id=current_user_id).first_or_404()

    data = json_object()
    if not data:
        return jsonify({"error": "Dados para atualização são obrigatórios"}), 400

    animal.identificacao = data.get('identificacao', animal.identificacao)
    animal.especie = data.get('especie', animal.especie)
    animal.raca = data.get('raca', animal.raca)
    animal.sexo = data.get('sexo', animal.sexo)
    animal.status = data.get('status', animal.status)
    animal.observacoes = data.get('observacoes', animal.observacoes)

    if data.get('data_nascimento'):
        try:
            animal.data_nascimento = datetime.strptime(data['data_nascimento'], '%Y-%m-%d')
        except (ValueError, TypeError):
            return jsonify({"error": "Formato de data de nascimento inválido. Use AAAA-MM-DD"}), 400

    try:
        db.session.commit()
        return jsonify({"message": "Dados do animal atualizados com sucesso!"}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": "Erro ao atualizar o animal."}), 500


@main_bp.route('/api/animais/<int:animal_id>', methods=['DELETE'])
@token_required
def delete_animal(animal_id, current_user_id, current_user):
    """
    Remove um animal do rebanho.
    """
    if current_user.is_admin:
        animal = db.get_or_404(Animal, animal_id)
    else:
        animal = Animal.query.filter_by(id=animal_id, user_id=current_user_id).first_or_404()

    try:
        db.session.delete(animal)
        db.session.commit()
        return jsonify({"message": "Animal removido do rebanho com sucesso!"}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": "Erro ao remover o animal."}), 500


# --- ROTAS PARA DASHBOARD (sumário básico) ---
@main_bp.route('/api/dashboard/summary', methods=['GET'])
@token_required
def get_dashboard_summary(current_user_id, current_user):
    if current_user.is_admin:
        total_produtores = Produtor.query.count()
        total_despesas = db.session.query(func.sum(Despesa.valor)).scalar() or 0
        total_itens_estoque = Estoque.query.count()
        total_plantios = Plantio.query.count()
        total_area_plantada = db.session.query(func.sum(Plantio.area_ha)).scalar() or 0
    else:
        main_produtor = Produtor.query.filter_by(user_id=current_user_id).first()
        if not main_produtor:
            return jsonify({
                "total_produtores": 0,
                "total_despesas": 0.0,
                "total_itens_estoque": 0,
                "total_plantios": 0,
                "total_area_plantada": 0.0
            })

        total_produtores = 1
        total_despesas = db.session.query(func.sum(Despesa.valor)).filter_by(produtor_id=main_produtor.id).scalar() or 0
        total_itens_estoque = Estoque.query.filter_by(produtor_id=main_produtor.id).count()
        total_plantios = Plantio.query.filter_by(produtor_id=main_produtor.id).count()
        total_area_plantada = db.session.query(func.sum(Plantio.area_ha)).filter_by(
            produtor_id=main_produtor.id).scalar() or 0

    return jsonify({
        "total_produtores": total_produtores,
        "total_despesas": float(total_despesas),
        "total_itens_estoque": total_itens_estoque,
        "total_plantios": total_plantios,
        "total_area_plantada": float(total_area_plantada)
    })


# --- ROTA: Dashboard de Métricas e Performance (Para o proprietário da app) ---
@main_bp.route('/api/dashboard/metrics', methods=['GET'])
@admin_required
def get_dashboard_metrics(current_user_id, current_user):
    total_users_registered = User.query.count()
    five_minutes_ago = utc_now() - timedelta(minutes=5)
    online_users_count = User.query.filter(User.last_activity_at >= five_minutes_ago).count()

    all_soil_analyses_global = UserActivityLog.query.filter_by(activity_type='soil_analysis').count()
    all_news_analyses_global = UserActivityLog.query.filter_by(activity_type='news_analysis').count()

    ai_feedback_counts_global = db.session.query(AIInteractionFeedback.interaction_type,
                                                 func.count(AIInteractionFeedback.id)) \
        .group_by(AIInteractionFeedback.interaction_type).all()
    ai_avg_ratings_global = db.session.query(AIInteractionFeedback.interaction_type,
                                             func.avg(AIInteractionFeedback.rating)) \
        .filter(AIInteractionFeedback.rating.isnot(None)) \
        .group_by(AIInteractionFeedback.interaction_type).all()

    regions_global = db.session.query(Produtor.region, func.count(Produtor.id)) \
        .filter(Produtor.region.isnot(None)) \
        .group_by(Produtor.region).all()
    property_types_global = db.session.query(Produtor.property_type, func.count(Produtor.id)) \
        .filter(Produtor.property_type.isnot(None)) \
        .group_by(Produtor.property_type).all()
    main_cultures_global = db.session.query(Produtor.main_culture, func.count(Produtor.id)) \
        .filter(Produtor.main_culture.isnot(None)) \
        .group_by(Produtor.main_culture).all()

    total_soil_analyses_user = UserActivityLog.query.filter_by(user_id=current_user_id,
                                                               activity_type='soil_analysis').count()
    total_news_analyses_user = UserActivityLog.query.filter_by(user_id=current_user_id,
                                                               activity_type='news_analysis').count()

    ai_feedback_counts_user = db.session.query(AIInteractionFeedback.interaction_type,
                                               func.count(AIInteractionFeedback.id)) \
        .filter(AIInteractionFeedback.user_id == current_user_id) \
        .group_by(AIInteractionFeedback.interaction_type).all()
    ai_avg_ratings_user = db.session.query(AIInteractionFeedback.interaction_type,
                                           func.avg(AIInteractionFeedback.rating)) \
        .filter(AIInteractionFeedback.user_id == current_user_id, AIInteractionFeedback.rating.isnot(None)) \
        .group_by(AIInteractionFeedback.interaction_type).all()

    main_produtor_profile = Produtor.query.filter_by(user_id=current_user_id).first()

    regions_user = []
    property_types_user = []
    main_cultures_user = []

    if main_produtor_profile:
        if main_produtor_profile.region:
            regions_user.append((main_produtor_profile.region, 1))
        if main_produtor_profile.property_type:
            property_types_user.append((main_produtor_profile.property_type, 1))
        if main_produtor_profile.main_culture:
            main_cultures_user.append((main_produtor_profile.main_culture, 1))

    return jsonify({
        "global_user_stats": {
            "total_registered_users": total_users_registered,
            "online_users": online_users_count,
            "total_soil_analyses_global": all_soil_analyses_global,
            "total_news_analyses_global": all_news_analyses_global,
            "feedback_counts_global": {fc[0]: fc[1] for fc in ai_feedback_counts_global},
            "average_ratings_global": {ar[0]: round(ar[1], 2) for ar in ai_avg_ratings_global},
            "regions_distribution_global": {r[0]: r[1] for r in regions_global},
            "property_types_distribution_global": {pt[0]: pt[1] for pt in property_types_global},
            "main_cultures_distribution_global": {mc[0]: mc[1] for mc in main_cultures_global}
        },
        "your_profile_stats": {
            "total_soil_analyses_conducted": total_soil_analyses_user,
            "total_news_analyses_conducted": total_news_analyses_user,
            "feedback_counts": {fc[0]: fc[1] for fc in ai_feedback_counts_user},
            "average_ratings": {ar[0]: round(ar[1], 2) for ar in ai_avg_ratings_user},
            "regions_distribution": {r[0]: r[1] for r in regions_user},
            "property_types_distribution": {pt[0]: pt[1] for pt in property_types_user},
            "main_cultures_distribution": {mc[0]: mc[1] for mc in main_cultures_user}
        }
    })


# --- ROTA PARA ANÁLISE DE SOLO POR FOTOGRAFIA (IA) ---
@main_bp.route('/api/soil-analysis', methods=['POST'])
@premium_required
@limiter.limit("5 per minute; 50 per day", override_defaults=True)
def soil_analysis(current_user_id, current_user):
    demo_only()
    data = json_object()
    try:
        demo_image(data.get("image"))
    except (ValueError, binascii.Error, UnidentifiedImageError, OSError, Image.DecompressionBombError):
        return jsonify({"error": "Envie uma imagem JPEG, PNG ou WebP válida de até 4 MB."}), 400

    db.session.add(UserActivityLog(user_id=current_user_id, activity_type="soil_analysis", details="Exemplo de solo consultado."))
    db.session.commit()
    return jsonify({
        "analysis_result": (
            "Exemplo fixo da demonstração local. A imagem foi validada, mas não foi analisada. "
            "Textura aparente, cor e presença de torrões são observações visuais. Uma análise "
            "laboratorial é necessária para medir pH, nutrientes e composição do solo."
        )
    })


@main_bp.route('/api/news-analysis', methods=['POST'])
@premium_required
@limiter.limit("5 per minute; 50 per day")
def news_analysis(current_user_id, current_user):
    demo_only()
    json_object()
    return jsonify({
        "analysis_result": (
            "Exemplo fixo. Para avaliar uma notícia de mercado, confira a data, "
            "a região e a fonte dos preços antes de comparar tendências."
        )
    })


@main_bp.route('/api/news-articles', methods=['GET'])
@premium_required
def get_news_articles(current_user_id, current_user):
    news_articles = NewsArticle.query.order_by(
        NewsArticle.published_date.desc()).all()
    articles_data = []
    for article in news_articles:
        articles_data.append({
            'id': article.id,
            'title': article.title,
            'content': article.content,
            'url': article.url,
            'published_date': article.published_date.isoformat(),
            'analysis_result': article.analysis_result,
            'user_id': article.user_id
        })
    return jsonify(articles_data)


@main_bp.route('/api/news-articles/<int:article_id>', methods=['DELETE'])
@premium_required
def delete_news_article(article_id, current_user_id, current_user):
    article = NewsArticle.query.filter_by(id=article_id).first_or_404()
    if not current_user.is_admin and article.user_id != current_user_id:
        return jsonify({"error": "Acesso negado. Você não tem permissão para excluir esta notícia."}), 403

    try:
        db.session.delete(article)
        db.session.commit()
        return jsonify({"message": "Artigo de notícia removido com sucesso!"}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": "Erro ao apagar artigo de notícia."}), 500


# Função auxiliar interna para buscar e analisar notícias (pode ser chamada por um agendador)
@main_bp.route('/api/news/fetch-and-analyze', methods=['POST'])
@premium_required
@limiter.limit("2 per hour")
def fetch_and_analyze_news(current_user_id, current_user):
    demo_only()
    return jsonify({"message": "A demonstração usa artigos de exemplo do banco local."})


@main_bp.route('/api/log_activity', methods=['POST'])
@token_required
def log_activity(current_user_id, current_user):
    data = json_object()
    activity_type = data.get('activity_type')
    details = data.get('details')

    if not isinstance(activity_type, str) or activity_type not in ACTIVITY_TYPES:
        return jsonify({"error": "Tipo de atividade não permitido."}), 400
    if details is not None and (
        not isinstance(details, str) or len(details) > ACTIVITY_DETAILS_MAX_LENGTH
    ):
        return jsonify({"error": "Os detalhes devem ter até 500 caracteres."}), 400
    details = details.strip() or None if isinstance(details, str) else None

    try:
        new_activity = UserActivityLog(
            user_id=current_user_id,
            activity_type=activity_type,
            details=details
        )
        db.session.add(new_activity)
        db.session.commit()
        return jsonify({"message": "Atividade registada com sucesso!"}), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": "Erro ao registar atividade."}), 500


@main_bp.route('/api/ai_feedback', methods=['POST'])
@token_required
@limiter.limit("10 per minute; 100 per day")
def submit_ai_feedback(current_user_id, current_user):
    data = json_object()
    interaction_type = data.get('interaction_type')
    rating = data.get('rating')
    comment = data.get('comment')
    related_entity_id = data.get('related_entity_id')

    if not isinstance(interaction_type, str) or interaction_type not in FEEDBACK_INTERACTION_TYPES:
        return jsonify({"error": "Tipo de interação não permitido."}), 400
    if type(rating) is not int or not 1 <= rating <= 5:
        return jsonify({"error": "A avaliação deve ser um número inteiro entre 1 e 5."}), 400
    if comment is not None:
        if not isinstance(comment, str) or len(comment) > FEEDBACK_COMMENT_MAX_LENGTH:
            return jsonify({"error": "O comentário deve ter até 2.000 caracteres."}), 400
        comment = comment.strip() or None
    if related_entity_id is not None and (
        type(related_entity_id) is not int or related_entity_id <= 0
    ):
        return jsonify({"error": "Identificador relacionado inválido."}), 400

    try:
        new_feedback = AIInteractionFeedback(
            user_id=current_user_id,
            interaction_type=interaction_type,
            rating=rating,
            comment=comment,
            related_entity_id=related_entity_id
        )
        db.session.add(new_feedback)
        db.session.commit()
        return jsonify({"message": "Feedback da IA enviado com sucesso!"}), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": "Erro ao enviar feedback da IA."}), 500


# --- NOVAS ROTAS DE ADMINISTRAÇÃO ---

@main_bp.route('/api/admin/users', methods=['GET'])
@admin_required
def admin_get_all_users(current_user_id, current_user):
    users = User.query.all()
    users_data = []
    for user in users:
        users_data.append({
            'id': user.id,
            'email': user.email,
            'is_premium': user.is_premium,
            'is_admin': user.is_admin,
            'last_activity_at': user.last_activity_at.isoformat() if user.last_activity_at else None
        })
    return jsonify(users_data)


@main_bp.route('/api/admin/toggle_premium/<int:user_id>', methods=['POST'])
@admin_required
def admin_toggle_premium(user_id, current_user_id, current_user):
    target_user = db.session.get(User, user_id)
    if not target_user:
        return jsonify({"error": "Usuário não encontrado."}), 404

    if target_user.id == current_user_id and target_user.is_admin:
        return jsonify({
            "error": "Um administrador não pode remover o próprio status premium ou de administrador via esta rota."}), 403
    if target_user.is_admin and target_user.id != current_user_id:
        return jsonify({"error": "Não é permitido alterar o status premium de outro administrador."}), 403

    target_user.is_premium = not target_user.is_premium
    try:
        db.session.commit()
        status = "ativado" if target_user.is_premium else "desativado"
        try:
            new_activity = UserActivityLog(user_id=current_user.id, activity_type='admin_toggle_premium',
                                           details=f'Admin {current_user.email} {status} premium para user ID: {user_id} ({target_user.email}).')
            db.session.add(new_activity)
            db.session.commit()
        except Exception as e:
            current_app.logger.exception("Erro ao registrar log de admin_toggle_premium.")
            db.session.rollback()

        return jsonify({
            "message": f"Status premium de {target_user.email} {status} com sucesso!",
            "user_id": target_user.id,
            "is_premium": target_user.is_premium
        }), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": "Erro ao alternar status premium."}), 500


@main_bp.route('/api/admin/online_users_count', methods=['GET'])
@admin_required
def admin_online_users_count(current_user_id, current_user):
    five_minutes_ago = utc_now() - timedelta(minutes=5)
    online_users_count = User.query.filter(User.last_activity_at >= five_minutes_ago).count()
    return jsonify({"online_users": online_users_count})


# --- ROTA: Chat com Amigo do Campo (Versão Gratuita) ---
@main_bp.route('/api/chat/amigo_do_campo', methods=['POST'])
@token_required
@limiter.limit("10 per minute; 200 per day")
def chat_amigo_do_campo(current_user_id, current_user):
    demo_only()
    message = json_object().get("message")
    if not isinstance(message, str) or not 1 <= len(message.strip()) <= 2000:
        return jsonify({"error": "Informe uma mensagem de até 2.000 caracteres."}), 400
    return jsonify({
        "response": (
            "Resposta fixa da demonstração local. Para acompanhar uma safra, "
            "registre a cultura, a área plantada, as datas e os gastos da propriedade."
        )
    })


@main_bp.route('/api/promotions', methods=['POST'])
@admin_required
def add_promotion(current_user_id, current_user):
    data = json_object()
    title = data.get('title')
    description = data.get("description")
    if description is not None and (not isinstance(description, str) or len(description) > 2000):
        return jsonify({"error": "Informe uma descrição de até 2.000 caracteres."}), 400
    image_base64 = data.get('image_base64')
    product_link = data.get('product_link')

    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 150:
        return jsonify({"error": "Informe um título de até 150 caracteres."}), 400
    try:
        link = urlsplit(product_link if isinstance(product_link, str) else "")
        if link.scheme not in {"https", "http"} or not link.hostname or link.username or link.password:
            raise ValueError()
    except ValueError:
        return jsonify({"error": "Informe um link HTTP ou HTTPS válido."}), 400

    image_url = None
    image_path = None
    if image_base64:
        try:
            image = demo_image(image_base64)
        except (ValueError, binascii.Error, UnidentifiedImageError, OSError, Image.DecompressionBombError):
            return jsonify({"error": "Envie uma imagem JPEG, PNG ou WebP válida de até 4 MB."}), 400

        folder = Path(current_app.instance_path) / "promotions"
        folder.mkdir(parents=True, exist_ok=True)
        filename = f"{uuid.uuid4()}.jpg"
        image_path = folder / filename
        image.save(image_path, format="JPEG", quality=88)
        image_url = url_for("main.uploaded_file", filename=filename)

    new_promotion = Promotion(
        title=title,
        description=description,
        image_url=image_url,
        product_link=product_link,
        user_id=current_user_id
    )

    try:
        db.session.add(new_promotion)
        # Log activity after successful commit
        activity_log = UserActivityLog(user_id=current_user.id, activity_type='admin_add_promotion',
                                       details=f'Admin {current_user.email} adicionou promoção: {title}.')
        db.session.add(activity_log)
        db.session.commit()

        return jsonify({
            "message": "Promoção adicionada com sucesso!",
            "promotion": {
                'id': new_promotion.id,
                'title': new_promotion.title,
                'description': new_promotion.description,
                'image_url': new_promotion.image_url,
                'product_link': new_promotion.product_link,
                'created_at': new_promotion.created_at.isoformat()
            }
        }), 201
    except Exception as e:
        db.session.rollback()
        if image_path is not None:
            image_path.unlink(missing_ok=True)
        current_app.logger.exception("Falha ao gravar promoção")
        return jsonify({"error": "Não foi possível salvar a promoção."}), 500


@main_bp.route('/api/promotions', methods=['GET'])
@token_required
def get_promotions(current_user_id, current_user):
    promotions = Promotion.query.order_by(Promotion.created_at.desc()).all()
    promotions_data = []
    for promo in promotions:
        promotions_data.append({
            'id': promo.id,
            'title': promo.title,
            'description': promo.description,
            'image_url': promo.image_url,
            'product_link': promo.product_link,
            'created_at': promo.created_at.isoformat(),
            'user_id': promo.user_id
        })
    return jsonify(promotions_data)


@main_bp.route('/api/promotions/<int:promotion_id>', methods=['DELETE'])
@admin_required
def delete_promotion(promotion_id, current_user_id, current_user):
    promotion = db.get_or_404(Promotion, promotion_id)
    image_url = promotion.image_url or ""
    filename = image_url.removeprefix("/static/uploads/promotions/")
    try:
        title_for_log = promotion.title
        db.session.delete(promotion)
        # Log activity after successful commit
        activity_log = UserActivityLog(user_id=current_user.id, activity_type='admin_delete_promotion',
                                       details=f'Admin {current_user.email} deletou promoção ID: {promotion_id} ({title_for_log}).')
        db.session.add(activity_log)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": "Erro ao remover promoção."}), 500

    if image_url.startswith("/static/uploads/promotions/") and PROMOTION_IMAGE_NAME.fullmatch(filename):
        image_path = Path(current_app.instance_path) / "promotions" / filename
        try:
            image_path.unlink(missing_ok=True)
        except OSError:
            current_app.logger.exception("Falha ao remover a imagem da promoção %s", promotion_id)
    return jsonify({"message": "Promoção removida com sucesso!"}), 200


# --- ROTA PARA FALE CONOSCO ---
@main_bp.route('/api/contact', methods=['POST'])
@token_required
@limiter.limit("5 per hour")
def contact_us(current_user_id, current_user):
    return jsonify({"error": "A demonstração local não envia e-mails."}), 503
