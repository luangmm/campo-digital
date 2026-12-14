import base64
import os
import re
from io import BytesIO
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from PIL import Image

from backend.app import create_app
from backend.app.extensions import db
from backend.app.models import AIInteractionFeedback, UserActivityLog


class CampoDigitalTest(TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, {
            "CAMPO_DEMO": "1", "DATABASE_URL": "sqlite://", "SECRET_KEY": "",
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.app = create_app()
        self.app.config["TESTING"] = True
        storage = TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        self.app.instance_path = storage.name
        self.client = self.app.test_client()
        with self.app.app_context():
            db.create_all()
            self.addCleanup(db.engine.dispose)

    def register(self, handle):
        credentials = {"name": handle, "email": f"{handle}@example.test", "password": "local-demo-password"}
        response = self.client.post("/api/register", json=credentials)
        self.assertEqual(response.status_code, 201, response.get_json())
        return credentials, {"Authorization": "Bearer " + response.get_json()["token"]}

    def test_home_and_authentication(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        with self.client.get("/static/logo_campodigital.jpg") as logo:
            self.assertEqual(logo.status_code, 200)
        self.assertEqual(self.client.get("/api/produtores").status_code, 401)
        credentials, headers = self.register("produtor")
        response = self.client.post("/api/login", json=credentials)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/api/admin/users", headers=headers).status_code, 403)
        self.assertEqual(self.client.get("/api/dashboard/metrics", headers=headers).status_code, 403)
        self.assertEqual(self.client.post("/api/register", json=credentials).status_code, 409)
        self.assertEqual(
            self.client.post("/api/mercadopago/create_subscription", headers=headers).status_code, 503,
        )

    def test_expense_crud_and_account_isolation(self):
        _, owner = self.register("titular")
        _, visitor = self.register("visitante")
        profile = self.client.post("/api/produtores", json={"nome": "Fazenda Exemplo"}, headers=owner)
        self.assertEqual(profile.status_code, 201, profile.get_json())

        expense = self.client.post("/api/despesas", json={"descricao": "Sementes", "valor": 120}, headers=owner)
        self.assertEqual(expense.status_code, 201, expense.get_json())
        expense_id = expense.get_json()["despesa"]["id"]
        path = f"/api/despesas/{expense_id}"

        self.assertEqual(self.client.get("/api/despesas", headers=visitor).get_json(), [])
        self.assertEqual(self.client.get(path, headers=visitor).status_code, 404)
        updated = self.client.put(path, json={"valor": 150}, headers=owner)
        self.assertEqual(updated.status_code, 200, updated.get_json())
        summary = self.client.get("/api/dashboard/summary", headers=owner)
        self.assertEqual(summary.status_code, 200, summary.get_json())
        self.assertEqual(summary.get_json()["total_despesas"], 150)
        self.assertEqual(self.client.delete(path, headers=owner).status_code, 200)
        self.assertEqual(self.client.get(path, headers=owner).status_code, 404)

    def test_security_response_headers(self):
        response = self.client.get("/")
        self.assertNotIn("Desenvolvido por", response.get_data(as_text=True))
        policy = response.headers["Content-Security-Policy"]
        self.assertIn("frame-ancestors 'none'", policy)
        nonce = re.search(r"script-src 'nonce-([^']+)'", policy)
        self.assertIsNotNone(nonce)
        self.assertEqual(response.get_data(as_text=True).count(f'nonce="{nonce.group(1)}"'), 3)
        self.assertNotEqual(policy, self.client.get("/").headers["Content-Security-Policy"])
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(self.client.get("/", headers={"Host": "outside.example.test"}).status_code, 400)
        self.assertEqual(self.client.get("/api/produtores").headers["Cache-Control"], "no-store")
        with self.client.get("/static/campo-digital.js") as script:
            self.assertEqual(script.status_code, 200)

    def test_stock_crops_and_herd_are_isolated(self):
        _, owner = self.register("gestor")
        _, visitor = self.register("vizinho")
        profile = self.client.post("/api/produtores", json={"nome": "Fazenda Modelo"}, headers=owner)
        self.assertEqual(profile.status_code, 201)
        records = (
            ("estoque", "item", {"item": "Ração", "quantidade": 10}, {"quantidade": 3}),
            ("plantios", "plantio", {"cultura": "Milho", "area_ha": 2, "data_plantio": "2026-10-01"}, {"area_ha": 4}),
            ("animais", "animal", {"identificacao": "B01", "especie": "Bovino"}, {"identificacao": "B02"}),
        )
        for collection, key, payload, changes in records:
            with self.subTest(collection=collection):
                route = f"/api/{collection}"
                created = self.client.post(route, headers=owner, json=payload)
                self.assertEqual(created.status_code, 201, created.get_json())
                record = f"{route}/{created.get_json()[key]['id']}"
                self.assertEqual(self.client.get(route, headers=visitor).get_json(), [])
                self.assertEqual(self.client.put(record, headers=visitor, json=changes).status_code, 404)
                self.assertEqual(self.client.delete(record, headers=visitor).status_code, 404)
                self.assertEqual(self.client.put(record, headers=owner, json=changes).status_code, 200)
                saved = self.client.get(route, headers=owner).get_json()[0]
                self.assertEqual({field: saved[field] for field in changes}, changes)
                self.assertEqual(self.client.delete(record, headers=owner).status_code, 200)
                self.assertEqual(self.client.get(route, headers=owner).get_json(), [])

    def test_login_rate_limit(self):
        options = dict(json={}, environ_overrides={"REMOTE_ADDR": "127.0.0.2"})
        for _ in range(10):
            self.assertEqual(self.client.post("/api/login", **options).status_code, 400)
        limited = self.client.post("/api/login", **options)
        self.assertEqual(limited.status_code, 429)
        self.assertTrue(limited.is_json)

    def test_activity_logging_accepts_frontend_events_and_limits_details(self):
        _, headers = self.register("telemetria")
        response = self.client.post(
            "/api/log_activity",
            headers=headers,
            json={"activity_type": "view_page", "details": "Página: homePage"},
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        self.assertEqual(
            self.client.post(
                "/api/log_activity", headers=headers,
                json={"activity_type": "evento_desconhecido"},
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                "/api/log_activity", headers=headers,
                json={"activity_type": "view_page", "details": "x" * 501},
            ).status_code,
            400,
        )
        with self.app.app_context():
            activity = UserActivityLog.query.filter_by(activity_type="view_page").one()
            self.assertEqual(activity.details, "Página: homePage")

    def test_ai_feedback_validation(self):
        _, headers = self.register("feedback")
        valid = self.client.post(
            "/api/ai_feedback",
            headers=headers,
            json={"interaction_type": "soil_analysis", "rating": 5, "comment": "Útil"},
        )
        self.assertEqual(valid.status_code, 201, valid.get_json())

        invalid_payloads = (
            {"interaction_type": "outro", "rating": 5},
            {"interaction_type": "soil_analysis", "rating": 0},
            {"interaction_type": "soil_analysis", "rating": 5, "comment": "x" * 2001},
            {"interaction_type": "news_analysis", "rating": 4, "related_entity_id": -1},
        )
        for payload in invalid_payloads:
            with self.subTest(payload=payload):
                response = self.client.post("/api/ai_feedback", headers=headers, json=payload)
                self.assertEqual(response.status_code, 400, response.get_json())

        with self.app.app_context():
            self.assertEqual(AIInteractionFeedback.query.count(), 1)

    def seed_admin_headers(self):
        runner = self.app.test_cli_runner()
        first = runner.invoke(args=["db", "seed"])
        self.assertEqual(first.exit_code, 0, repr(first.exception))
        self.assertIn("produtor@campodigital.test", first.output)
        admin = re.search(r"Admin: (\S+) \| senha local: (\S+)", first.output)
        self.assertIsNotNone(admin)
        email, password = admin.groups()
        response = self.client.post("/api/login", json={"email": email, "password": password})
        self.assertEqual(response.status_code, 200)
        return {"Authorization": "Bearer " + response.get_json()["token"]}

    def test_seed_does_not_overwrite_users(self):
        headers = self.seed_admin_headers()
        self.assertEqual(self.client.get("/api/admin/users", headers=headers).status_code, 200)
        self.assertEqual(self.client.get("/api/dashboard/metrics", headers=headers).status_code, 200)
        repeat = self.app.test_cli_runner().invoke(args=["db", "seed"])
        self.assertNotEqual(repeat.exit_code, 0)
        self.assertIn("já contém", repeat.output)

    def test_promotion_image_is_reencoded_and_removed_with_record(self):
        headers = self.seed_admin_headers()
        with BytesIO() as buffer:
            with Image.new("RGB", (8, 8), "green") as image:
                image.save(buffer, format="PNG")
            encoded = base64.b64encode(buffer.getvalue()).decode("ascii")

        route = "/api/promotions"
        payload = {"title": "Oferta de exemplo", "product_link": "https://example.test/produto"}
        rejected = self.client.post(route, headers=headers, json={**payload, "image_base64": "YQ=="})
        self.assertEqual(rejected.status_code, 400)
        created = self.client.post(route, headers=headers, json={**payload, "image_base64": encoded})
        self.assertEqual(created.status_code, 201, created.get_json())
        promotion = created.get_json()["promotion"]
        with self.client.get(promotion["image_url"]) as response:
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.mimetype, "image/jpeg")
            self.assertTrue(response.get_data().startswith(b"\xff\xd8\xff"))
        self.assertEqual(self.client.delete(f"{route}/{promotion['id']}", headers=headers).status_code, 200)
        self.assertEqual(self.client.get(promotion["image_url"]).status_code, 404)

