from .extensions import db
from datetime import datetime, timezone


def utc_now():
    """Retorna UTC sem fuso para manter compatibilidade com as colunas SQLite atuais."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(db.Model):
    """
    Modelo de dados para representar um utilizador (produtor rural com login).
    """
    __tablename__ = 'users'

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(128), nullable=False)
    is_premium = db.Column(db.Boolean, default=False)
    is_admin = db.Column(db.Boolean, default=False)
    last_activity_at = db.Column(db.DateTime, default=utc_now)

    # NOVO: Campo para armazenar o ID da assinatura do Mercado Pago
    mercadopago_subscription_id = db.Column(db.String(255), nullable=True, unique=True)

    # Relacionamentos: um utilizador pode ter muitos produtores, despesas, itens de stock e plantios
    produtores = db.relationship('Produtor', backref='user', lazy='dynamic', cascade="all, delete-orphan")
    despesas = db.relationship('Despesa', backref='user', lazy='dynamic', cascade="all, delete-orphan")
    estoque_itens = db.relationship('Estoque', backref='user', lazy='dynamic', cascade="all, delete-orphan")
    plantios = db.relationship('Plantio', backref='user', lazy='dynamic', cascade="all, delete-orphan")
    news_articles = db.relationship('NewsArticle', backref='user', lazy='dynamic',
                                    cascade="all, delete-orphan")
    promotions = db.relationship('Promotion', backref='user', lazy='dynamic', cascade="all, delete-orphan")
    # NOVO RELACIONAMENTO: Adicionado para animais
    animais = db.relationship('Animal', backref='user', lazy='dynamic', cascade="all, delete-orphan")


    # Relacionamentos para Coleta de Dados
    activity_logs = db.relationship('UserActivityLog', backref='user', lazy='dynamic', cascade="all, delete-orphan")
    ai_feedback = db.relationship('AIInteractionFeedback', backref='user', lazy='dynamic', cascade="all, delete-orphan")

    def __repr__(self):
        return f'<User {self.email}>'


class Produtor(db.Model):
    """
    Modelo de dados para representar um produtor rural.
    Adicionados campos para perfil do utilizador.
    """
    __tablename__ = 'produtores'

    id = db.Column(db.Integer, primary_key=True)
    nome = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(120), unique=False, nullable=False)
    telefone = db.Column(db.String(20), nullable=True)
    propriedade = db.Column(db.String(120), nullable=True)
    data_cadastro = db.Column(db.DateTime, default=utc_now)

    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)

    # NOVOS CAMPOS PARA PERFIL DO PRODUTOR (para dados de inteligência de mercado)
    region = db.Column(db.String(100), nullable=True)  # Ex: "Sudeste", "Nordeste"
    property_type = db.Column(db.String(50), nullable=True)  # Ex: "Pequena", "Média", "Grande"
    main_culture = db.Column(db.String(100), nullable=True)  # Ex: "Milho", "Soja", "Gado", "Café"

    despesas = db.relationship('Despesa', backref='produtor', lazy='dynamic', cascade="all, delete-orphan")
    estoque_itens = db.relationship('Estoque', backref='produtor', lazy='dynamic', cascade="all, delete-orphan")
    plantios = db.relationship('Plantio', backref='produtor', lazy='dynamic', cascade="all, delete-orphan")
    # NOVO RELACIONAMENTO: Adicionado para animais
    animais = db.relationship('Animal', backref='produtor', lazy='dynamic', cascade="all, delete-orphan")


    def __repr__(self):
        return f'<Produtor {self.nome}>'


class Despesa(db.Model):
    """
    Modelo de dados para registar despesas.
    """
    __tablename__ = 'despesas'

    id = db.Column(db.Integer, primary_key=True)
    descricao = db.Column(db.String(200), nullable=False)
    valor = db.Column(db.Float, nullable=False)
    data = db.Column(db.DateTime, default=utc_now)
    categoria = db.Column(db.String(50), nullable=True)

    produtor_id = db.Column(db.Integer, db.ForeignKey('produtores.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)

    def __repr__(self):
        return f'<Despesa {self.descricao} - {self.valor}>'


class Estoque(db.Model):
    """
    Modelo de dados para registar itens em stock.
    """
    __tablename__ = 'estoque_itens'

    id = db.Column(db.Integer, primary_key=True)
    item = db.Column(db.String(120), nullable=False)
    quantidade = db.Column(db.Float, nullable=False)
    unidade = db.Column(db.String(20), nullable=True)
    data_entrada = db.Column(db.DateTime, default=utc_now)
    localizacao = db.Column(db.String(100), nullable=True)

    produtor_id = db.Column(db.Integer, db.ForeignKey('produtores.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)

    def __repr__(self):
        return f'<Estoque {self.item} - {self.quantidade} {self.unidade}>'


class Plantio(db.Model):
    """
    Modelo de dados para registar informações sobre plantios/safras.
    """
    __tablename__ = 'plantios'

    id = db.Column(db.Integer, primary_key=True)
    cultura = db.Column(db.String(100), nullable=False)
    area_ha = db.Column(db.Float, nullable=False)
    data_plantio = db.Column(db.DateTime, nullable=False)
    data_colheita_prevista = db.Column(db.DateTime, nullable=True)
    status = db.Column(db.String(50), default='Em Andamento')
    observacoes = db.Column(db.Text, nullable=True)

    produtor_id = db.Column(db.Integer, db.ForeignKey('produtores.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)

    def __repr__(self):
        return f'<Plantio {self.cultura} - {self.area_ha}ha>'


# NOVO MODELO: Adicionado para a gestão de rebanho
class Animal(db.Model):
    """
    Modelo de dados para registrar informações sobre animais do rebanho.
    """
    __tablename__ = 'animais'

    id = db.Column(db.Integer, primary_key=True)
    identificacao = db.Column(db.String(100), nullable=False)  # Ex: Brinco 101, "Mimoso"
    especie = db.Column(db.String(50), nullable=False) # Ex: Bovino, Suíno, Ave, Caprino
    raca = db.Column(db.String(100), nullable=True) # Ex: Nelore, Angus, Holandês
    sexo = db.Column(db.String(10), nullable=True) # Ex: Macho, Fêmea
    data_nascimento = db.Column(db.DateTime, nullable=True)
    status = db.Column(db.String(50), default='Ativo') # Ex: Ativo, Vendido, Abate, Morto
    observacoes = db.Column(db.Text, nullable=True)

    # Chaves estrangeiras para associar ao produtor e ao usuário
    produtor_id = db.Column(db.Integer, db.ForeignKey('produtores.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)

    def __repr__(self):
        return f'<Animal {self.identificacao} - {self.especie}>'


class NewsArticle(db.Model):
    """
    Modelo de dados para armazenar artigos de notícias analisados pela IA.
    """
    __tablename__ = 'news_articles'

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(500), nullable=False)
    content = db.Column(db.Text, nullable=False)
    url = db.Column(db.String(500), unique=True,
                    nullable=True)
    published_date = db.Column(db.DateTime, default=utc_now)
    analysis_result = db.Column(db.Text, nullable=True)

    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)

    def __repr__(self):
        return f'<NewsArticle {self.title}>'


class Promotion(db.Model):
    """
    Modelo de dados para armazenar promoções de produtos afiliados.
    """
    __tablename__ = 'promotions'

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(255), nullable=False)
    description = db.Column(db.Text, nullable=True)
    image_url = db.Column(db.String(500), nullable=True)
    product_link = db.Column(db.String(500), nullable=False)
    created_at = db.Column(db.DateTime, default=utc_now)

    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)

    def __repr__(self):
        return f'<Promotion {self.title}>'


class UserActivityLog(db.Model):
    """
    Regista atividades do utilizador para análise de frequência de uso e comportamento.
    """
    __tablename__ = 'user_activity_logs'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    activity_type = db.Column(db.String(100), nullable=False)
    timestamp = db.Column(db.DateTime, default=utc_now)
    details = db.Column(db.Text, nullable=True)

    def __repr__(self):
        return f'<UserActivityLog {self.activity_type} for User {self.user_id}>'


class AIInteractionFeedback(db.Model):
    """
    Armazena o feedback dos produtores sobre as interações com a IA.
    """
    __tablename__ = 'ai_interaction_feedback'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    interaction_type = db.Column(db.String(100), nullable=False)
    rating = db.Column(db.Integer, nullable=True)
    comment = db.Column(db.Text, nullable=True)
    timestamp = db.Column(db.DateTime, default=utc_now)
    related_entity_id = db.Column(db.Integer, nullable=True)

    def __repr__(self):
        return f'<AIInteractionFeedback {self.interaction_type} classificação {self.rating} by User {self.user_id}>'
