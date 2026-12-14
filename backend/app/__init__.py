from datetime import datetime, timedelta
from pathlib import Path
import secrets

import click
from flask import Flask, g, request, jsonify
from flask.cli import with_appcontext
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

from ..config import Config
from .extensions import bcrypt, db
from .models import (
    AIInteractionFeedback, Animal, Despesa, Estoque, NewsArticle, Plantio,
    Produtor, User, UserActivityLog, utc_now,
)


limiter = Limiter(
    key_func=get_remote_address, # Usa o endereço IP remoto como chave para a limitação
    default_limits=["200 per day", "50 per hour"] # Limites padrão para todas as rotas
)


def create_app():
    """
    Cria e configura uma instância do aplicativo Flask.
    """
    app = Flask(__name__)
    app.config.from_object(Config)
    Config.apply(app)
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)

    db.init_app(app)
    bcrypt.init_app(app)

    # NOVO: Inicializa o Flask-Limiter com o app
    limiter.init_app(app)

    # NOVO: Tratamento de erro para quando o limite de requisições é excedido
    @app.after_request
    def protect_response(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        nonce = g.get("csp_nonce")
        script_source = f"'nonce-{nonce}'" if nonce else "'none'"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; "
            f"script-src {script_source}; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src https://fonts.gstatic.com; img-src 'self' data: https://images.unsplash.com; "
            "connect-src 'self'"
        )
        if nonce or request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(413)
    def request_too_large(error):
        return jsonify({"error": "O envio ultrapassa 6 MB."}), 413

    @app.errorhandler(429)
    def ratelimit_handler(e):
        return jsonify({"error": "Limite de requisições excedido. Por favor, tente novamente mais tarde."}), 429

    # IMPORTA E REGISTA AS ROTAS AQUI, DEPOIS QUE O APP E AS EXTENSÕES ESTÃO PRONTOS
    from .routes import main_bp
    app.register_blueprint(main_bp)

    # --- Comandos CLI para o Banco de Dados ---

    @app.cli.group("db")
    def db_commands():
        """
        Comandos de gestão da base de dados.
        """
        pass

    @db_commands.command("create")
    @with_appcontext
    def create_db():
        """
        Cria todas as tabelas da base de dados definidas nos modelos.
        """
        db.create_all()
        click.echo("Base de dados e tabelas criadas com sucesso!")

    @db_commands.command("seed")
    @with_appcontext
    def seed_db():
        """Cria contas e registros fictícios em um banco local vazio."""
        if not app.config["DEMO_MODE"]:
            raise click.ClickException("O seed é exclusivo do modo demonstração.")
        db.create_all()
        if User.query.first() is not None:
            raise click.ClickException("O banco já contém usuários. Use um banco vazio para o seed.")

        test_user_email = "produtor@campodigital.test"
        test_user_password = secrets.token_urlsafe(18)
        hashed_password = bcrypt.generate_password_hash(test_user_password).decode("utf-8")

        user = User(
            email=test_user_email,
            password_hash=hashed_password,
            is_premium=True, # Acesso aos exemplos Premium
            is_admin=False, # Não é admin
            last_activity_at=utc_now() # Define a última atividade
        )
        db.session.add(user)

        # Cria o utilizador ADMINISTRADOR com o e-mail específico
        admin_email = "admin@campodigital.test"
        admin_password = secrets.token_urlsafe(18)
        hashed_admin_password = bcrypt.generate_password_hash(admin_password).decode('utf-8')

        admin_user = User(
            email=admin_email,
            password_hash=hashed_admin_password,
            is_premium=True, # Admin é premium por padrão
            is_admin=True, # É admin
            last_activity_at=utc_now() # Define a última atividade
        )
        db.session.add(admin_user)

        db.session.flush()


        # Dados de Produtor (associados ao utilizador de teste) - COM OS NOVOS CAMPOS
        produtor1 = Produtor(
            nome='João da Silva', email='joao@campodigital.test', telefone=None,
            propriedade='Fazenda Boa Esperança', user_id=user.id,
            region='Sudeste', property_type='Média', main_culture='Milho'
        )
        produtor2 = Produtor(
            nome='Maria Oliveira', email='maria@campodigital.test', telefone=None,
            propriedade='Sítio Flores', user_id=admin_user.id,
            region='Nordeste', property_type='Pequena', main_culture='Café'
        )
        produtor_admin = Produtor(
            nome='Admin Fazendeiro', email=admin_email, telefone=None,
            propriedade='Sede Admin', user_id=admin_user.id,
            region='Sudeste', property_type='Grande', main_culture='Diversas'
        )


        db.session.add(produtor1)
        db.session.add(produtor2)
        db.session.add(produtor_admin)
        db.session.flush()

        # Dados de Despesa (associados ao utilizador e produtores)
        despesa1 = Despesa(descricao='Adubo NPK', valor=500.50, categoria='Insumos', data=datetime(2025, 5, 10),
                           produtor_id=produtor1.id, user_id=user.id)
        despesa2 = Despesa(descricao='Salário Mão de Obra', valor=1200.00, categoria='Mão de Obra',
                           data=datetime(2025, 5, 20), produtor_id=produtor1.id, user_id=user.id)
        despesa4 = Despesa(descricao='Vacina Gado', valor=800.00, categoria='Sanidade Animal',
                           data=datetime(2025, 6, 5), produtor_id=produtor_admin.id, user_id=admin_user.id)
        despesa_admin = Despesa(descricao='Software de Gestão', valor=1490.00, categoria='Tecnologia', data=datetime(2025, 6, 20),
                                produtor_id=produtor_admin.id, user_id=admin_user.id)

        db.session.add(despesa1)
        db.session.add(despesa2)
        db.session.add(despesa4)
        db.session.add(despesa_admin)

        # Dados de Estoque (associados ao utilizador e produtores)
        estoque1 = Estoque(item='Sementes de Milho Híbrido', quantidade=50.0, unidade='sacos',
                           data_entrada=datetime(2025, 4, 15), produtor_id=produtor1.id,
                           localizacao='Armazém Principal', user_id=user.id)
        estoque2 = Estoque(item='Ração para Gado', quantidade=200.0, unidade='kg', data_entrada=datetime(2025, 5, 1),
                           produtor_id=produtor1.id, localizacao='Curral', user_id=user.id)
        estoque4 = Estoque(item='Pasto em formação', quantidade=5.0, unidade='ha',
                           data_entrada=datetime(2025, 3, 1), produtor_id=produtor_admin.id,
                           localizacao='Área Pastagem', user_id=admin_user.id)
        estoque_admin = Estoque(item='Servidor', quantidade=1.0, unidade='unidade', data_entrada=datetime(2025, 1, 1),
                                localizacao='Sala de TI', produtor_id=produtor_admin.id, user_id=admin_user.id)

        db.session.add(estoque1)
        db.session.add(estoque2)
        db.session.add(estoque4)
        db.session.add(estoque_admin)

        # Dados de Plantio (associados ao utilizador e produtores)
        plantio1 = Plantio(cultura='Milho Safrinha', area_ha=10.5, data_plantio=datetime(2025, 2, 1),
                           data_colheita_prevista=datetime(2025, 7, 1), status='Em Andamento',
                           observacoes='Bom desenvolvimento inicial. Clima favorável.',
                           produtor_id=produtor1.id, user_id=user.id)
        plantio2 = Plantio(cultura='Soja', area_ha=25.0, data_plantio=datetime(2024, 10, 20),
                           data_colheita_prevista=datetime(2025, 3, 15), status='Concluído',
                           observacoes='Colheita recorde, boa produtividade.',
                           produtor_id=produtor1.id, user_id=user.id)
        plantio_admin = Plantio(cultura='Monitoramento de Dados', area_ha=0.0, data_plantio=datetime(2025, 1, 1),
                                data_colheita_prevista=None, status='Em Andamento',
                                observacoes='Infraestrutura de dados para gestão do app.',
                                produtor_id=produtor_admin.id, user_id=admin_user.id)

        db.session.add(plantio1)
        db.session.add(plantio2)
        db.session.add(plantio_admin)

        # --- NOVO: DADOS DE EXEMPLO PARA ANIMAIS ---
        animal1 = Animal(
            identificacao='Brinco #152', especie='Bovino', raca='Nelore', sexo='Fêmea',
            data_nascimento=datetime(2023, 3, 10), status='Ativo',
            observacoes='Vaca matriz saudável.', produtor_id=produtor1.id, user_id=user.id
        )
        animal2 = Animal(
            identificacao='Brinco #201', especie='Bovino', raca='Angus', sexo='Macho',
            data_nascimento=datetime(2024, 1, 5), status='Ativo',
            observacoes='Bezerro para engorda.', produtor_id=produtor1.id, user_id=user.id
        )
        animal_admin = Animal(
            identificacao='Galinha 01', especie='Ave', raca='Poedeira', sexo='Fêmea',
            status='Ativo', produtor_id=produtor_admin.id, user_id=admin_user.id
        )
        db.session.add(animal1)
        db.session.add(animal2)
        db.session.add(animal_admin)
        # --- FIM DOS DADOS DE ANIMAIS ---

        # Dados de Notícia de exemplo (associados ao utilizador de teste)
        news1 = NewsArticle(
            title="Seca no Sul afeta produção de milho e soja",
            content="A região Sul do Brasil enfrenta uma seca prolongada, impactando severamente as lavouras de milho e soja. Produtores estão preocupados com a quebra de safra.",
            url="http://example.com/noticia-seca-milho-soja",
            published_date=datetime(2025, 1, 10),
            analysis_result="Impacto Negativo: Redução de oferta, possível aumento de preços para commodities como milho e soja. Produtores devem considerar irrigação ou culturas mais resistentes à seca. Risco de alta nos custos de ração para pecuária.",
            user_id=admin_user.id
        )
        news2 = NewsArticle(
            title="Acordo comercial impulsiona exportação de carne bovina brasileira",
            content="Um novo acordo comercial com países asiáticos promete abrir novos mercados para a carne bovina brasileira, impulsionando as exportações e os preços no mercado interno.",
            url="http://example.com/noticia-carne-exportacao",
            published_date=datetime(2025, 1, 20),
            analysis_result="Impacto Positivo: Aumento na demanda e valorização da carne bovina. Produtores de gado podem planear expansão ou retenção de rebanho. Bom momento para investir em infraestrutura de pecuária.",
            user_id=admin_user.id
        )
        db.session.add(news1)
        db.session.add(news2)

        news_admin = NewsArticle(
            title="Novas funcionalidades de gestão no Campo Digital",
            content="O Campo Digital lançou novas ferramentas de administração para gerenciar usuários e monitorar o sistema.",
            url="http://example.com/noticia-admin-features",
            published_date=utc_now(),
            analysis_result="Importante para a gestão interna do aplicativo, permitindo controle sobre as assinaturas Premium e monitoramento de desempenho.",
            user_id=admin_user.id
        )
        db.session.add(news_admin)

        # --- NOVOS DADOS DE EXEMPLO PARA AS TABELAS DE LOG E FEEDBACK ---

        # Exemplos de UserActivityLog para usuário normal
        activity1 = UserActivityLog(user_id=user.id, activity_type='login', timestamp=utc_now() - timedelta(days=6), details='Sessão iniciada na web')
        activity2 = UserActivityLog(user_id=user.id, activity_type='view_dashboard', timestamp=utc_now() - timedelta(days=5), details='Visualizou dashboard')
        activity3 = UserActivityLog(user_id=user.id, activity_type='soil_analysis', timestamp=utc_now() - timedelta(days=4), details='Análise de solo via IA')
        activity4 = UserActivityLog(user_id=user.id, activity_type='view_news', timestamp=utc_now() - timedelta(days=3), details='Visualizou notícias')
        activity5 = UserActivityLog(user_id=user.id, activity_type='login', timestamp=utc_now() - timedelta(hours=2), details='Sessão iniciada recentemente')
        activity6 = UserActivityLog(user_id=user.id, activity_type='add_produtor_profile', timestamp=utc_now() - timedelta(days=10), details='Perfil de produtor adicionado')
        activity7 = UserActivityLog(user_id=user.id, activity_type='view_page', timestamp=utc_now() - timedelta(days=1), details='Página: profilePage')

        db.session.add_all([activity1, activity2, activity3, activity4, activity5, activity6, activity7])

        # Exemplos de UserActivityLog para usuário admin
        admin_activity1 = UserActivityLog(user_id=admin_user.id, activity_type='login', timestamp=utc_now() - timedelta(minutes=5), details='Sessão iniciada como admin.')
        admin_activity2 = UserActivityLog(user_id=admin_user.id, activity_type='view_admin_page', timestamp=utc_now() - timedelta(minutes=2), details='Visualizou página de administração.')
        admin_activity3 = UserActivityLog(user_id=admin_user.id, activity_type='toggle_premium', timestamp=utc_now() - timedelta(minutes=1), details=f'Ativou premium para user ID: {user.id}.')

        db.session.add_all([admin_activity1, admin_activity2, admin_activity3])


        # Exemplos de AIInteractionFeedback
        feedback1 = AIInteractionFeedback(user_id=user.id, interaction_type='soil_analysis', rating=5, comment='Análise muito precisa e útil!', timestamp=utc_now() - timedelta(days=3))
        feedback2 = AIInteractionFeedback(user_id=user.id, interaction_type='news_analysis', rating=4, comment='Boas recomendações sobre o mercado.', related_entity_id=news1.id, timestamp=utc_now() - timedelta(days=2))
        feedback3 = AIInteractionFeedback(user_id=user.id, interaction_type='soil_analysis', rating=3, comment='Ajudou, mas esperava mais detalhes sobre nutrientes.', timestamp=utc_now() - timedelta(days=1))
        feedback4 = AIInteractionFeedback(user_id=user.id, interaction_type='news_analysis', rating=5, comment='Excelente insight!', related_entity_id=news2.id, timestamp=utc_now() - timedelta(hours=5))
        admin_feedback = AIInteractionFeedback(user_id=admin_user.id, interaction_type='news_analysis', rating=5, comment='Funcionalidades admin bem integradas!', related_entity_id=news_admin.id, timestamp=utc_now() - timedelta(minutes=3))


        db.session.add_all([feedback1, feedback2, feedback3, feedback4, admin_feedback])

        db.session.commit()
        click.echo(f"Produtor: {test_user_email} | senha local: {test_user_password}")
        click.echo(f"Admin: {admin_email} | senha local: {admin_password}")

        click.echo("Base de dados preenchida com dados de exemplo e associada aos utilizadores de teste e admin!")
        click.echo("Novos dados de perfil de produtor, logs de atividade e feedback de IA também foram adicionados.")
        click.echo("Dados de exemplo para animais também foram adicionados.") # MENSAGEM ADICIONADA

    # --- Fim dos Comandos CLI ---

    return app
