import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from urllib.error import URLError
from unittest.mock import Mock, patch

from openpyxl import load_workbook
from docx import Document
from pypdf import PdfReader

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app as candidatures_app


class ApplicationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        template_file = Path(self.temp_dir.name) / "cv_domains.md"
        profiles = (
            "Curieux et agile, spécialiste du reporting.",
            "Data Scientist en océanographie.",
            "Ingénieur en génétique statistique.",
            "Data Scientist et modélisation prédictive.",
            "Statisticien et recherche.",
        )
        template_file.write_text(
            "\n".join(
                f"## {index}. Exemple\n### Profil\n{profile}\n"
                "### Compétences\nPython, Microsoft Forms\n"
                "### Expériences professionnelles\n"
                "**Data Analyst | Parker Aerospace | avr. 2026 - sept. 2026**\n- Rapports.\n"
                "**Analyste | Université d'Angers | oct. 2025 - mars 2026**\n- Analyses.\n"
                "**Data Scientist | POKAPOK & IMT Atlantique | mars 2025 - sept. 2025**\n- Modèles.\n"
                "**Statisticien | Kara Ville, Togo | fév. 2021 - août 2022**\n- Budgets.\n"
                "### Formation\n- Master Data Sciences.\n### Langues\nFrançais.\n"
                for index, profile in enumerate(profiles, start=1)
            ),
            encoding="utf-8",
        )
        template_patch = patch.object(candidatures_app, "CV_DOMAIN_FILE", template_file)
        template_patch.start()
        self.addCleanup(template_patch.stop)
        candidatures_app.app.config.update(
            TESTING=True,
            DATABASE=str(Path(self.temp_dir.name) / "test.sqlite3"),
        )
        with candidatures_app.app.app_context():
            candidatures_app.init_db()
        self.client = candidatures_app.app.test_client()

    def post_form(self, path, data):
        self.client.get("/")
        with self.client.session_transaction() as session:
            data["csrf_token"] = session["csrf_token"]
        return self.client.post(path, data=data)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_add_offer_and_update_status(self):
        response = self.post_form(
            "/applications",
            data={
                "company": "Exemple SA",
                "position": "Analyste",
                "job_description": "Analyser des donnees.",
            },
        )
        self.assertEqual(response.status_code, 302)
        with candidatures_app.app.app_context():
            application = candidatures_app.get_db().execute(
                "SELECT * FROM applications"
            ).fetchone()
            application_id = application["id"]
        response = self.post_form(
            f"/applications/{application_id}/update",
            data={
                "status": "Candidature envoyee",
                "notes": "Relancer lundi",
                "reply": "",
                "company": "Entreprise corrigée",
                "company_address": "20 avenue Exemple",
            },
        )
        self.assertEqual(response.status_code, 302)
        with candidatures_app.app.app_context():
            application = candidatures_app.get_application(application_id)
            self.assertEqual(application["status"], "Candidature envoyee")
            self.assertEqual(application["company"], "Entreprise corrigée")
            self.assertEqual(application["notes"], "Relancer lundi")
            self.assertEqual(application["company_address"], "20 avenue Exemple")

    def test_application_title_removes_company_and_linkedin_suffix_for_documents(self):
        application = {
            "position": "Data Scientist /AI Engineer | Eulidia | LinkedIn",
            "company": "Eulidia",
            "location": "",
        }
        self.assertEqual(
            candidatures_app.cv_role_title(application, upper=False),
            "Data Scientist /AI Engineer",
        )

    def test_search_page_title_is_not_presented_as_job_or_international_mobility(self):
        application = {"position": "statistics jobs in Montréal, QC", "company": "Genetec", "location": ""}
        self.assertEqual(candidatures_app.cv_role_title(application, upper=False, language="fr"), "Candidature")
        self.assertEqual(candidatures_app.cv_location({"location": "Angers"}, "fr", application), "Angers")
        self.assertEqual(candidatures_app.cv_role_title({"position": "Data Scientist", "company": "Exemple"}, upper=False), "Data Scientist")

    def test_can_correct_imported_job_title_and_location(self):
        self.post_form("/applications", data={"company": "Exemple", "position": "statistics jobs in Montréal, QC"})
        with candidatures_app.app.app_context():
            application_id = candidatures_app.get_db().execute("SELECT id FROM applications").fetchone()["id"]
        page = self.client.get(f"/?selected={application_id}").get_data(as_text=True)
        self.assertIn("ressemble à une recherche d’offres", page)
        self.post_form(f"/applications/{application_id}/update", data={
            "position": "Statisticien", "location": "Montréal, QC", "status": "A analyser",
        })
        with candidatures_app.app.app_context():
            application = candidatures_app.get_application(application_id)
            self.assertEqual(application["position"], "Statisticien")
            self.assertEqual(application["location"], "Montréal, QC")

    def test_profile_and_company_postal_addresses_are_saved(self):
        response = self.post_form(
            "/profile",
            data={
                "full_name": "Nom Exemple",
                "postal_address": "12 rue des Donnees\n49000 Angers",
                "resume_source": "SQL et Python",
            },
        )
        self.assertEqual(response.status_code, 302)
        response = self.post_form(
            "/applications",
            data={
                "company": "Exemple",
                "position": "Data Analyst",
                "company_address": "20 avenue des Donnees\n49000 Angers",
            },
        )
        self.assertEqual(response.status_code, 302)
        with candidatures_app.app.app_context():
            profile = candidatures_app.get_profile()
            application = candidatures_app.get_db().execute(
                "SELECT * FROM applications"
            ).fetchone()
            self.assertIn("12 rue des Donnees", profile["postal_address"])
            self.assertIn("20 avenue des Donnees", application["company_address"])

    def test_profile_social_links_are_saved_and_rendered_in_cv_header(self):
        response = self.post_form(
            "/profile",
            data={
                "linkedin_url": "linkedin.com/in/moubarak",
                "portfolio_url": "https://portfolio.example/projects",
            },
        )
        self.assertEqual(response.status_code, 302)
        with candidatures_app.app.app_context():
            profile = candidatures_app.get_profile()
            self.assertEqual(profile["linkedin_url"], "https://linkedin.com/in/moubarak")
            self.assertEqual(profile["portfolio_url"], "https://portfolio.example/projects")
            source = candidatures_app.make_cv_latex(
                profile, {"position": "Data", "company": "X"}, "PROFIL\nProfil court."
            )
            self.assertIn(r"\href{https://linkedin.com/in/moubarak}{LinkedIn}", source)
            self.assertIn(r"\href{https://portfolio.example/projects}{Portfolio}", source)
            fallback_text = "\n".join(
                page.extract_text() or ""
                for page in PdfReader(candidatures_app.make_pdf(
                    profile,
                    {"position": "Data", "company": "X"},
                    "PROFIL\nProfil court.",
                    "cv",
                )).pages
            )
            self.assertIn("LinkedIn", fallback_text)
            self.assertIn("Portfolio", fallback_text)
            if candidatures_app.shutil.which("xelatex"):
                pdf_text = PdfReader(candidatures_app.compile_latex(source)).pages[0].extract_text()
                self.assertIn("LinkedIn", pdf_text)
                self.assertIn("Portfolio", pdf_text)

    def test_cv_cleanup_fixes_parallel_bullet_grammar(self):
        content = (
            "Production d'indicateurs fiables et appliquer des principes de gouvernance des données.\n"
            "Administration de bases de données éducatives et contrôler leur qualité."
        )

        cleaned = candidatures_app.clean_cv_draft(content)

        self.assertIn("application des principes de gouvernance des données", cleaned)
        self.assertIn("et contrôle de leur qualité", cleaned)

    def test_research_work_section_renders_in_cv_exports(self):
        publication = (
            "Travaux de recherche en génétique statistique - co-auteur. "
            "The likelihood ratio test for gene mapping in the general framework "
            "of location-scale families - avec Charles-Elie Rabier et Céline Delmas "
            "- disponible sur HAL : https://hal.science/hal-05757737/"
        )
        content = f"PROFIL\nStatisticien.\nTRAVAUX DE RECHERCHE\n- {publication}"
        with candidatures_app.app.app_context():
            profile = candidatures_app.get_profile()
            application = {"position": "Statisticien", "company": "Exemple"}
            latex = candidatures_app.make_cv_latex(profile, application, content)
            docx = candidatures_app.make_cv_docx(profile, application, content)

        self.assertIn(r"\cvsection{Travaux de recherche}", latex)
        self.assertIn("The likelihood ratio test for gene mapping", latex)
        docx_text = "\n".join(
            paragraph.text for paragraph in Document(io.BytesIO(docx.getvalue())).paragraphs
        )
        self.assertIn("TRAVAUX DE RECHERCHE", docx_text)
        self.assertIn("The likelihood ratio test for gene mapping", docx_text)
        self.assertIn("https://hal.science/hal-05757737/", docx_text)

    def test_health_cv_includes_verified_research_work_without_changing_other_cvs(self):
        application = {
            "position": "Biostatisticien",
            "job_description": "Analyse de données cliniques et essais cliniques.",
        }
        source = (
            "The likelihood ratio test for gene mapping in the general framework "
            "of location-scale families. Charles-Elie Rabier, Moubarak Lassissi, "
            "Céline Delmas. https://hal.science/hal-05757737/"
        )
        cv = "PROFIL\nStatisticien.\nFORMATION\nMaster de statistique."

        health_cv = candidatures_app.include_health_publication(
            cv, application, source
        )
        other_cv = candidatures_app.include_health_publication(
            cv,
            {"position": "Data Analyst", "job_description": "Power BI et SQL."},
            source,
        )
        data_science_cv = candidatures_app.include_health_publication(
            cv,
            {"position": "Data Scientist", "job_description": "Machine learning et statistiques."},
            source,
        )
        repeated_cv = candidatures_app.include_health_publication(
            health_cv, application, source
        )

        self.assertIn("TRAVAUX DE RECHERCHE", health_cv)
        self.assertIn(candidatures_app.HEALTH_PUBLICATION_TITLE, health_cv)
        self.assertIn(candidatures_app.HEALTH_PUBLICATION_URL, health_cv)
        self.assertIn("co-auteur", health_cv)
        self.assertIn(candidatures_app.HEALTH_PUBLICATION_AUTHORS, health_cv)
        self.assertNotIn("—", health_cv)
        self.assertEqual(health_cv.count(candidatures_app.HEALTH_PUBLICATION_TITLE), 1)
        self.assertEqual(repeated_cv, health_cv)
        self.assertIn(candidatures_app.HEALTH_PUBLICATION_TITLE, data_science_cv)
        self.assertEqual(other_cv, cv)
        self.assertEqual(
            candidatures_app.include_health_publication(cv, application, "CV sans article"),
            cv,
        )

    def test_profile_rejects_invalid_social_link(self):
        response = self.post_form("/profile", data={"linkedin_url": "javascript:alert(1)"})
        self.assertEqual(response.status_code, 302)
        with candidatures_app.app.app_context():
            self.assertEqual(candidatures_app.get_profile()["linkedin_url"], "")

    def test_export_contains_headers_and_offer(self):
        self.post_form(
            "/applications",
            data={"company": "Exemple SA", "position": "Analyste"},
        )
        response = self.client.get("/export.xlsx")
        self.assertEqual(response.status_code, 200)
        workbook = load_workbook(io.BytesIO(response.data), read_only=True)
        sheet = workbook["Candidatures"]
        self.assertEqual(sheet.cell(1, 1).value, "Entreprise")
        self.assertEqual(sheet.cell(2, 1).value, "Exemple SA")

    def test_home_page_renders_empty_state(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Le tableau est prêt".encode(), response.data)

    def test_project_library_and_detail_render_seeded_projects(self):
        library = self.client.get("/projects")
        self.assertEqual(library.status_code, 200)
        self.assertIn("SolarWatch".encode(), library.data)
        self.assertIn("Tableau de bord Power BI".encode(), library.data)
        self.assertIn("QuantDashboard".encode(), library.data)
        self.assertIn("Survie clinique bayésienne".encode(), library.data)
        self.assertIn("Prévision solaire bayésienne".encode(), library.data)
        self.assertIn("glycémie simulée".encode(), library.data)
        self.assertIn("Ajouter un autre projet".encode(), library.data)

        detail = self.client.get("/projects/solarwatch")
        self.assertEqual(detail.status_code, 200)
        self.assertIn("Projet personnel".encode(), detail.data)
        self.assertIn("pas de pannes labellisées".encode(), detail.data)
        self.assertIn("pas encore accessible à un recruteur".encode(), detail.data)

        bi_detail = self.client.get("/projects/power-bi-transactions-india")
        self.assertEqual(bi_detail.status_code, 200)
        self.assertIn("Power Automate".encode(), bi_detail.data)
        self.assertIn("transactions par secteur".encode(), bi_detail.data)

        quant_detail = self.client.get("/projects/quantdashboard")
        self.assertEqual(quant_detail.status_code, 200)
        self.assertIn("RPostgres".encode(), quant_detail.data)
        self.assertIn("drawdown maximal".encode(), quant_detail.data)

        bayesian_detail = self.client.get("/projects/modelisation-bayesienne")
        self.assertEqual(bayesian_detail.status_code, 200)
        self.assertIn("inférence a posteriori".encode(), bayesian_detail.data)
        self.assertIn("Monte-Carlo".encode(), bayesian_detail.data)

        pbc_detail = self.client.get("/projects/pbc-rstan-survival")
        self.assertEqual(pbc_detail.status_code, 200)
        self.assertIn("zéro divergence".encode(), pbc_detail.data)
        self.assertIn("0,85".encode(), pbc_detail.data)

        solar_bayesian_detail = self.client.get("/projects/prevision-solaire-bayesienne")
        self.assertEqual(solar_bayesian_detail.status_code, 200)
        self.assertIn("Normal-Inverse-Gamma".encode(), solar_bayesian_detail.data)
        self.assertIn("2 495,88".encode(), solar_bayesian_detail.data)

        glycemia_detail = self.client.get(
            "/projects/glycemie-series-temporelles-stochastiques"
        )
        self.assertEqual(glycemia_detail.status_code, 200)
        self.assertIn("40 trajectoires".encode(), glycemia_detail.data)
        self.assertIn("ne sont pas encore implémentées".encode(), glycemia_detail.data)
        self.assertIn("sans données réelles de patients".encode(), glycemia_detail.data)

    def test_bayesian_projects_rank_for_relevant_offers(self):
        with candidatures_app.app.app_context():
            projects = candidatures_app.get_projects()
            survival_ranked = candidatures_app.rank_projects(
                "Analyse de survie clinique avec RStan, modèle Weibull et données censurées",
                projects,
            )
            solar_ranked = candidatures_app.rank_projects(
                "Prévision solaire probabiliste en Python avec régression bayésienne et Gibbs",
                projects,
            )
            general_ranked = candidatures_app.rank_projects(
                "Data Analyst Python SQL tableaux de bord",
                projects,
            )

        self.assertEqual(survival_ranked[0]["slug"], "pbc-rstan-survival")
        self.assertEqual(solar_ranked[0]["slug"], "prevision-solaire-bayesienne")
        recommended_general = [
            item["slug"] for item in general_ranked if item["match_score"] > 0
        ][:2]
        self.assertNotIn("pbc-rstan-survival", recommended_general)
        self.assertNotIn("prevision-solaire-bayesienne", recommended_general)

    def test_glycemia_project_ranks_for_biological_time_series_offers(self):
        with candidatures_app.app.app_context():
            projects = candidatures_app.get_projects()
            ranked = candidatures_app.rank_projects(
                "Analyse de séries temporelles de glycémie simulée en R, "
                "processus d'Ornstein-Uhlenbeck et estimation par maximum de vraisemblance",
                projects,
            )

        self.assertEqual(
            ranked[0]["slug"],
            "glycemie-series-temporelles-stochastiques",
        )

    def test_gasoline_nir_project_is_ranked_for_chemometrics_offers(self):
        with candidatures_app.app.app_context():
            projects = candidatures_app.get_projects()
            ranked = candidatures_app.rank_projects(
                "Analyse de spectres NIR, chimiométrie PLS et prototype R Shiny",
                projects,
            )

        self.assertEqual(ranked[0]["slug"], "gasoline-nir-pcr-pls-shiny")
        self.assertEqual(
            ranked[0]["title"],
            "NIR Spectra Analysis: PCR, PLS, and Shiny Demo",
        )
        self.assertIn("does not use digestate samples", ranked[0]["description"])

    def test_existing_gasoline_project_title_is_migrated_without_overwriting_custom_title(self):
        with candidatures_app.app.app_context():
            database = candidatures_app.get_db()
            database.execute(
                """UPDATE projects SET title = ?, summary = ?
                   WHERE slug = ?""",
                (
                    "Chimiométrie NIR - PCR et PLS avec Shiny",
                    "Analyse de spectres NIR du jeu gasoline avec modèles PCR/PLS, "
                    "validation croisée et démonstration interactive Shiny.",
                    "gasoline-nir-pcr-pls-shiny",
                ),
            )
            database.commit()
            candidatures_app.init_db()
            title = database.execute(
                "SELECT title FROM projects WHERE slug = ?",
                ("gasoline-nir-pcr-pls-shiny",),
            ).fetchone()["title"]
            self.assertEqual(
                title, "NIR Spectra Analysis: PCR, PLS, and Shiny Demo"
            )
            summary = database.execute(
                "SELECT summary FROM projects WHERE slug = ?",
                ("gasoline-nir-pcr-pls-shiny",),
            ).fetchone()["summary"]
            self.assertIn("NIR spectra analysis", summary)

            database.execute(
                "UPDATE projects SET title = ? WHERE slug = ?",
                ("Mon titre personnalisé", "gasoline-nir-pcr-pls-shiny"),
            )
            database.commit()
            candidatures_app.init_db()
            title = database.execute(
                "SELECT title FROM projects WHERE slug = ?",
                ("gasoline-nir-pcr-pls-shiny",),
            ).fetchone()["title"]
            self.assertEqual(title, "Mon titre personnalisé")

    def test_bayesian_catalog_copy_is_added_to_cv_without_coursework_framing(self):
        with candidatures_app.app.app_context():
            project = candidatures_app.get_db().execute(
                "SELECT * FROM projects WHERE slug = 'modelisation-bayesienne'"
            ).fetchone()
            cv = candidatures_app.inject_selected_projects(
                "PROFIL\nStatisticien.", [project]
            )

        self.assertIn("Compétences : Statistique bayésienne", cv)
        self.assertNotIn("- Formulé des modèles bayésiens", cv)
        self.assertNotIn("Réalisé le projet", cv)
        self.assertNotIn("Projet personnel", cv)
        self.assertNotIn("Exercices R", cv)

    def test_biostatistics_projects_show_verified_actions_without_repeated_personal_labels(self):
        projects = [
            next(item for item in candidatures_app.PROJECT_SEEDS if item["slug"] == slug)
            for slug in (
                "statistiques-grande-dimension",
                "detection-qtl-r",
                "pbc-rstan-survival",
            )
        ]
        offer_text = "Analyse de données omiques, détection de QTL et modèle de survie Weibull avec RStan."

        cv = candidatures_app.inject_selected_projects(
            "PROFIL\nBiostatisticien.", projects, offer_text
        )

        self.assertNotIn("Analysé en R des jeux de données omiques et de survie en grande dimension.", cv)
        self.assertNotIn("Détecté des QTL avec des scripts R.", cv)
        self.assertNotIn("Ajusté un modèle Weibull AFT tenant compte de la censure à droite.", cv)
        self.assertNotIn("Projet personnel", cv)
        self.assertNotIn("Réalisé le projet", cv)
        for line in cv.splitlines():
            if line.startswith("- Compétences :"):
                self.assertLessEqual(len(line.split(",")), 5)

    def test_quantdashboard_is_selected_for_relevant_offer_and_added_to_cv_context(self):
        response = self.post_form("/applications", data={
            "company": "Exemple",
            "position": "Analyste quantitatif R Shiny",
            "job_description": (
                "Développer un dashboard R Shiny pour analyser les marchés financiers, "
                "la volatilité, la Value at Risk et les séries temporelles."
            ),
        })
        self.assertEqual(response.status_code, 302)
        with candidatures_app.app.app_context():
            application = candidatures_app.get_db().execute(
                "SELECT * FROM applications"
            ).fetchone()
            application_id = application["id"]
            candidatures_app.ensure_application_project_choices(application)
            projects = candidatures_app.selected_application_projects(application_id)
            self.assertEqual(projects[0]["slug"], "quantdashboard")
            prompt = candidatures_app.build_prompt(
                "cv",
                candidatures_app.get_profile(),
                application,
                selected_projects=projects,
            )
            cv = candidatures_app.inject_selected_projects(
                "PROFIL\nAnalyste quantitatif.", projects
            )
            self.assertIn("PostgreSQL hébergé sur Neon", prompt)
            self.assertIn("moyennes mobiles à 20, 50 et 200 jours", prompt)
            self.assertIn("R, Shiny", cv)

    def test_projects_can_be_added_and_updated_with_validated_public_url(self):
        with candidatures_app.app.app_context():
            project_id = candidatures_app.get_db().execute(
                "SELECT id FROM projects WHERE slug = 'solarwatch'"
            ).fetchone()["id"]

        response = self.post_form("/projects/save", data={
            "project_id": str(project_id),
            "title": "SolarWatch actualisé",
            "summary": "Résumé vérifié.",
            "description": "Périmètre documenté.",
            "skills": "Python, LSTM",
            "keywords": "solaire, prévision",
            "highlights": "Résultat réellement observé",
            "public_url": "github.com/exemple/solarwatch",
        })
        self.assertEqual(response.status_code, 302)
        with candidatures_app.app.app_context():
            project = candidatures_app.get_db().execute(
                "SELECT * FROM projects WHERE id = ?", (project_id,)
            ).fetchone()
            self.assertEqual(project["title"], "SolarWatch actualisé")
            self.assertEqual(project["public_url"], "https://github.com/exemple/solarwatch")
            self.assertEqual(project["highlights"], "Résultat réellement observé")

        response = self.post_form("/projects/save", data={
            "title": "Projet ajouté",
            "summary": "Résumé du projet.",
            "description": "Description du projet.",
            "skills": "Python",
            "keywords": "python, analyse",
            "highlights": "Test documenté",
            "public_url": "javascript:alert(1)",
        })
        self.assertEqual(response.status_code, 302)
        with candidatures_app.app.app_context():
            self.assertIsNone(candidatures_app.get_db().execute(
                "SELECT id FROM projects WHERE slug = 'projet-ajoute'"
            ).fetchone())

        response = self.post_form("/projects/save", data={
            "title": "Projet ajouté",
            "summary": "Résumé du projet.",
            "description": "Description du projet.",
            "skills": "Python",
            "keywords": "python, analyse",
            "highlights": "Test documenté",
            "public_url": "",
        })
        self.assertEqual(response.status_code, 302)
        with candidatures_app.app.app_context():
            self.assertIsNotNone(candidatures_app.get_db().execute(
                "SELECT id FROM projects WHERE slug = 'projet-ajoute'"
            ).fetchone())

    def test_relevant_projects_are_persisted_and_used_in_cv_prompt_and_content(self):
        response = self.post_form("/applications", data={
            "company": "TotalEnergies",
            "position": "Ingénieur Data Solaire et IA",
            "job_description": (
                "Analyser la production photovoltaïque, détecter les anomalies "
                "des onduleurs et prévoir la production avec un modèle LSTM."
            ),
        })
        self.assertEqual(response.status_code, 302)
        with candidatures_app.app.app_context():
            application = candidatures_app.get_db().execute(
                "SELECT * FROM applications"
            ).fetchone()
            application_id = application["id"]
            choices = candidatures_app.ensure_application_project_choices(application)
            self.assertEqual(choices[0]["slug"], "solarwatch")
            solarwatch = next(item for item in choices if item["slug"] == "solarwatch")
            self.assertEqual(solarwatch["is_selected"], 1)
            projects = candidatures_app.selected_application_projects(application_id)
            prompt = candidatures_app.build_prompt(
                "cv",
                candidatures_app.get_profile(),
                application,
                selected_projects=projects,
            )
            self.assertIn("PROJETS SÉLECTIONNÉS", prompt)
            self.assertIn("Le jeu ne contient pas de pannes labellisées", prompt)

            cv = candidatures_app.inject_selected_projects(
                "PROFIL\nData analyst.", projects, application["job_description"]
            )
            self.assertIn("PROJETS", cv)
            self.assertNotIn("Projet personnel", cv)
            self.assertIn("Compétences :", cv)
            self.assertNotIn("PROJETS\nSolarWatch\nUn résultat inventé", cv)
            self.assertLessEqual(len(projects), 2)

    def test_parker_project_hides_confidential_figures_and_uses_past_tense(self):
        project = next(
            item for item in candidatures_app.PROJECT_SEEDS
            if item["slug"] == "prevision-ventes-multi-sites"
        )
        project = dict(project)
        project["highlights"] = "\n".join(project["highlights"])

        self.assertNotIn("six sites", project["summary"])
        prompt_context = candidatures_app.project_prompt_context([project])
        self.assertIn("données internes non publics", prompt_context)
        self.assertIn("Ne reprends aucun chiffre", prompt_context)
        self.assertNotIn("six sites", prompt_context)
        self.assertNotIn("Comparaison d'un réseau de neurones", prompt_context)

        cv = candidatures_app.inject_selected_projects("PROFIL\nAnalyste.", [project])
        self.assertIn("Projet professionnel", cv)
        self.assertIn("- Compétences :", cv)
        self.assertNotIn("- Contribué à un projet d'analyse et de prévision", cv)
        self.assertNotIn("six sites", cv)
        self.assertNotIn("Prévisions téléchargeables", cv)

    def test_cv_past_tense_and_parker_confidentiality_are_enforced(self):
        cv = (
            "EXPERIENCES PROFESSIONNELLES\n"
            "DATA ANALYST 04/2026 - 09/2026\nParker Aerospace\n"
            "- Prévoir les ventes de six sites : extraction SQL sur DB2.\n"
            "DATA ANALYST 10/2025 - 03/2026\nUniversité d'Angers\n"
            "- Réaliser des analyses ANOVA multifactorielles.\n"
            "PROJETS\nTableau de bord\nProjet personnel\n"
            "- Concevoir un rapport Power BI pour explorer des transactions.\n"
        )

        prepared = candidatures_app.prepare_cv_text(cv)

        self.assertIn("- Prévu les ventes multi-sites : extraction SQL sur DB2.", prepared)
        self.assertIn("- Réalisé des analyses ANOVA multifactorielles.", prepared)
        self.assertIn(
            "- Conçu un rapport Power BI et exploré des transactions.",
            prepared,
        )
        self.assertNotIn("J'ai", prepared)
        self.assertNotIn("Ai ", prepared)
        self.assertNotIn("six sites", prepared)

    def test_cv_includes_both_selected_projects_in_the_original_layout(self):
        projects = [
            {
                "title": "Projet le plus pertinent",
                "summary": "Surveillance photovoltaïque.",
                "skills": "Python, pandas, LSTM",
                "highlights": "C-index de 0,71 sur test chronologique",
                "public_url": "https://github.com/example/solar",
            },
            {
                "title": "Projet secondaire",
                "summary": "Autre projet de machine learning.",
                "skills": "Python, scikit-learn",
                "highlights": "Résultat secondaire",
                "public_url": "",
            },
            {
                "title": "Projet statistique",
                "summary": "Analyse statistique vérifiable.",
                "skills": "R, Stan",
                "highlights": "",
                "public_url": "",
            },
            {
                "title": "Projet supplémentaire",
                "summary": "Autre analyse de données.",
                "skills": "Python, SQL",
                "highlights": "",
                "public_url": "",
            },
        ]
        content = candidatures_app.inject_selected_projects(
            "PROFIL\nData analyst.\nFORMATION\nMaster Data", projects
        )
        self.assertIn("Projet le plus pertinent", content)
        self.assertNotIn("C-index de 0,71 sur test chronologique", content)
        self.assertIn("- Compétences : Python, pandas, LSTM", content)
        self.assertIn("https://github.com/example/solar", content)
        self.assertIn("Projet secondaire", content)
        self.assertIn("Projet statistique", content)
        self.assertIn("Projet supplémentaire", content)

        source = candidatures_app.make_cv_latex(
            {"full_name": "Nom Exemple", "email": "", "phone": "", "location": ""},
            {"position": "Data Analyst", "company": "Exemple"},
            content,
        )
        self.assertIn(r"\cvsection{Projets}", source)
        self.assertIn(r"\href{\detokenize{https://github.com/example/solar}}", source)
        self.assertIn("{Code sur GitHub}", source)
        self.assertIn("Projet secondaire", source)
        self.assertIn("Projet statistique", source)
        self.assertIn("Projet supplémentaire", source)
        if candidatures_app.shutil.which("xelatex"):
            pdf = PdfReader(candidatures_app.compile_latex(source, one_page=True))
            self.assertEqual(len(pdf.pages), 1)
            self.assertIn("Projet le plus pertinent", pdf.pages[0].extract_text())

    def test_cv_project_title_uses_a_single_plain_hyphen(self):
        project = {
            "title": "Pipeline MLOps — classification du cancer du sein",
            "summary": "Pipeline reproductible.",
            "skills": "Python, scikit-learn",
            "highlights": "",
            "public_url": "",
        }
        cv = candidatures_app.inject_selected_projects("PROFIL\nData analyst.", [project])
        self.assertIn("Pipeline MLOps - classification du cancer du sein", cv)
        self.assertNotIn("—", cv)
        self.assertNotIn("–", cv)

    def test_cv_injection_replaces_all_duplicate_project_sections(self):
        draft = (
            "PROFIL\nData analyst.\n"
            "PROJETS\nAncien projet un\n- Description une.\n"
            "FORMATION\nMaster Data\n"
            "PROJECTS\nAncien projet deux\n- Description deux.\n"
        )
        projects = [{
            "title": "Projet sélectionné",
            "summary": "Résumé vérifié.",
            "skills": "Python",
            "highlights": "Résultat vérifiable",
            "public_url": "",
        }]
        updated = candidatures_app.inject_selected_projects(draft, projects)
        self.assertEqual(
            sum(
                candidatures_app.CV_SECTION_ALIASES.get(
                    candidatures_app.normalize_heading(line),
                    candidatures_app.normalize_heading(line),
                ) == "PROJETS"
                for line in updated.splitlines()
            ),
            1,
        )
        self.assertIn("Projet sélectionné", updated)
        self.assertNotIn("Ancien projet un", updated)
        self.assertNotIn("Ancien projet deux", updated)
        self.assertLess(updated.index("PROJETS"), updated.index("FORMATION"))

    def test_application_project_selection_is_limited_to_four(self):
        self.post_form("/applications", data={
            "company": "Exemple",
            "position": "Data",
            "job_description": "machine learning data science Python analyse",
        })
        with candidatures_app.app.app_context():
            application_id = candidatures_app.get_db().execute(
                "SELECT id FROM applications"
            ).fetchone()["id"]
            choices = candidatures_app.ensure_application_project_choices(
                candidatures_app.get_application(application_id)
            )
            project_ids = [str(choice["id"]) for choice in choices[:5]]
        response = self.post_form(
            f"/applications/{application_id}/projects",
            data={"project_ids": project_ids[:4]},
        )
        self.assertEqual(response.status_code, 302)
        with candidatures_app.app.app_context():
            selected = candidatures_app.selected_application_projects(application_id)
            self.assertEqual(len(selected), 4)
        self.post_form(
            f"/applications/{application_id}/projects",
            data={"project_ids": project_ids},
        )
        with candidatures_app.app.app_context():
            selected = candidatures_app.selected_application_projects(application_id)
            self.assertEqual(len(selected), 4)

    def test_experience_selection_is_per_application_and_filters_base_cv(self):
        base_cv = (
            "PROFIL\nStatisticien.\n"
            "EXPERIENCES PROFESSIONNELLES\n"
            "Statisticien budgétaire\nDirection financière\n2022 - 2024\n"
            "- Suivi budgétaire et analyse des écarts.\n"
            "Assistant commercial\nEntreprise Exemple\n2020 - 2021\n"
            "- Gestion des ventes et suivi des clients.\n"
            "FORMATION\nMaster Statistique\n"
        )
        self.post_form("/profile", data={"resume_source": "Statisticien.", "base_cv": base_cv})
        self.post_form("/applications", data={
            "company": "Exemple",
            "position": "Statisticien suivi budgétaire",
            "job_description": "Suivi budgétaire et analyse statistique.",
        })
        with candidatures_app.app.app_context():
            application = candidatures_app.get_db().execute(
                "SELECT * FROM applications"
            ).fetchone()
            application_id = application["id"]
            choices = candidatures_app.ensure_application_experience_choices(
                application, base_cv
            )
            selected_key = next(
                choice["experience_key"]
                for choice in choices
                if choice["organisation"] == "Direction financière"
            )

        response = self.post_form(
            f"/applications/{application_id}/experiences",
            data={"experience_keys": [selected_key]},
        )
        self.assertEqual(response.status_code, 302)
        with candidatures_app.app.app_context():
            application = candidatures_app.get_application(application_id)
            choices = candidatures_app.ensure_application_experience_choices(
                application, base_cv
            )
            self.assertEqual(
                [item["organisation"] for item in candidatures_app.selected_application_experiences(choices)],
                ["Direction financière"],
            )

        response = self.post_form(
            f"/applications/{application_id}/draft/from-base",
            data={},
        )
        self.assertEqual(response.status_code, 302)
        with candidatures_app.app.app_context():
            draft = candidatures_app.get_application(application_id)["cv_draft"]
        self.assertIn("Direction financière", draft)
        self.assertNotIn("Entreprise Exemple", draft)

    def test_project_primary_choice_is_respected_and_generation_saves_unsaved_selection(self):
        self.post_form("/profile", data={"resume_source": "Data analyst, Python, machine learning."})
        self.post_form("/applications", data={
            "company": "Exemple",
            "position": "Ingénieur data énergie",
            "job_description": (
                "Projet solaire photovoltaïque, détection d'anomalies, prévision LSTM. "
                "Pipeline reproductible machine learning avec scikit-learn et régression logistique."
            ),
        })
        with candidatures_app.app.app_context():
            application = candidatures_app.get_db().execute(
                "SELECT * FROM applications"
            ).fetchone()
            application_id = application["id"]
            choices = candidatures_app.ensure_application_project_choices(application)
            solarwatch = next(item for item in choices if item["slug"] == "solarwatch")
            mlops = next(item for item in choices if item["slug"] == "mlops-breast-cancer")
            error = candidatures_app.save_application_project_selection(
                application,
                [str(solarwatch["id"]), str(mlops["id"])],
                str(solarwatch["id"]),
            )
            self.assertIsNone(error)
            selected = candidatures_app.selected_application_projects(application_id)
            self.assertEqual(selected[0]["slug"], "solarwatch")

        page = self.client.get(f"/?selected={application_id}")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'name="primary_project_id"', page.data)
        self.assertIn(b"project_selection_submitted", page.data)

        desired_id = str(mlops["id"])
        other_selected_id = str(solarwatch["id"])
        with patch(
            "app.generate_with_ollama",
            return_value="PROFIL\nAnalyste de données.\nFORMATION\nMaster Data.",
        ):
            response = self.post_form(
                f"/applications/{application_id}/draft",
                data={
                    "kind": "cv",
                    "provider": "ollama",
                    "project_selection_submitted": "1",
                    "project_ids": [other_selected_id, desired_id],
                    "primary_project_id": desired_id,
                },
            )
        self.assertEqual(response.status_code, 302)
        with candidatures_app.app.app_context():
            application = candidatures_app.get_application(application_id)
            selected = candidatures_app.selected_application_projects(application_id)
            self.assertEqual(
                [project["slug"] for project in selected],
                ["mlops-breast-cancer", "solarwatch"],
            )
            self.assertIn("Pipeline MLOps - classification du cancer du sein", application["cv_draft"])
            self.assertIn("SolarWatch - surveillance", application["cv_draft"])

    def test_home_page_renders_one_application_table_header(self):
        self.post_form(
            "/applications",
            data={"company": "Exemple SA", "position": "Analyste"},
        )
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data.count(b"<th>Poste</th>"), 1)

    def test_post_without_csrf_token_is_rejected(self):
        response = self.client.post(
            "/applications", data={"company": "X", "position": "Y"}
        )
        self.assertEqual(response.status_code, 400)

    def test_pdf_resume_text_is_extracted_and_saved(self):
        page = Mock()
        page.extract_text.return_value = "Nom Exemple\nCompetence Python"
        reader = Mock()
        reader.pages = [page]
        with patch("app.PdfReader", return_value=reader):
            response = self.post_form(
                "/profile",
                data={
                    "full_name": "Nom Exemple",
                    "resume_pdf": (io.BytesIO(b"%PDF-test"), "cv.pdf"),
                },
            )
        self.assertEqual(response.status_code, 302)
        with candidatures_app.app.app_context():
            profile = candidatures_app.get_profile()
            self.assertIn("Competence Python", profile["resume_source"])

    def test_latex_reference_extracts_readable_cv_content(self):
        source = r"""\documentclass{article}
\newcommand{\cvsection}[1]{command definition}
\begin{document}
\textcolor{accent}{DATA SCIENTIST}
\cvsection{Expériences professionnelles}
\cventry{DATA SCIENTIST}{ACME}{2024 - 2025}
\begin{cvitems}
\item Analyser les données avec Python.
\item Utiliser SQL et Power BI.
\end{cvitems}
\cvsection{Compétences clés}
\begin{cvitems}
\item Modélisation statistique
\end{cvitems}
\end{document}"""
        extracted = candidatures_app.extract_latex_text(source)
        self.assertIn("Expériences professionnelles", extracted)
        self.assertIn("DATA SCIENTIST", extracted)
        self.assertIn("Analyser les données avec Python.", extracted)
        self.assertIn("Modélisation statistique", extracted)
        self.assertNotIn("documentclass", extracted)
        self.assertNotIn("command definition", extracted)
        self.assertNotIn("accent", extracted)

    def test_reference_documents_are_combined_deduplicated_and_removable(self):
        response = self.post_form(
            "/reference-documents",
            data={
                "reference_files": [
                    (
                        io.BytesIO(
                            b"\\begin{document}\\cvsection{Competences}\\item SQL\\item Python\\end{document}"
                        ),
                        "cv-data.tex",
                    ),
                    (io.BytesIO(b"Python\nPower BI\nR"), "cv-bi.txt"),
                ]
            },
        )
        self.assertEqual(response.status_code, 302)
        with candidatures_app.app.app_context():
            documents = candidatures_app.get_reference_documents()
            self.assertEqual(len(documents), 2)
            profile = dict(candidatures_app.get_profile())
            profile["resume_source"] = "SQL\nPython"
            prompt = candidatures_app.build_prompt(
                "cv",
                profile,
                {"position": "Data Analyst", "company": "Exemple", "location": "", "job_description": "SQL"},
                documents,
            )
            self.assertIn("Power BI", prompt)
            self.assertEqual(prompt.count("Python"), 1)
            document_id = documents[0]["id"]

        response = self.post_form(f"/reference-documents/{document_id}/delete", data={})
        self.assertEqual(response.status_code, 302)
        with candidatures_app.app.app_context():
            self.assertEqual(len(candidatures_app.get_reference_documents()), 1)

    def test_generation_can_use_reference_documents_without_primary_cv_text(self):
        self.post_form(
            "/applications",
            data={
                "company": "Exemple",
                "position": "Data Analyst",
                "job_description": "Power BI et SQL.",
            },
        )
        with candidatures_app.app.app_context():
            application_id = candidatures_app.get_db().execute(
                "SELECT id FROM applications"
            ).fetchone()["id"]
        self.post_form(
            "/reference-documents",
            data={"reference_files": [(io.BytesIO(b"SQL\nPower BI\nReporting"), "cv.txt")]},
        )
        with patch("app.generate_with_ollama", return_value="PROFIL\nAnalyste.") as generate:
            response = self.post_form(
                f"/applications/{application_id}/draft", data={"kind": "cv"}
            )
        self.assertEqual(response.status_code, 302)
        self.assertIn("Power BI", generate.call_args.args[0])
        with candidatures_app.app.app_context():
            self.assertEqual(
                candidatures_app.get_application(application_id)["cv_draft"],
                    "PROFIL\nAnalyste.\n\nPROJETS\n"
                    "Tableau de bord Power BI - transactions en Inde\n"
                    "- Compétences : Power BI, conception de tableaux de bord, "
                    "visualisation de données, analyse métier, Power Automate",
                )

    def test_copilot_generation_requires_consent_and_uses_selected_provider(self):
        self.post_form(
            "/profile",
            data={"resume_source": "Analyste de données, Python et SQL."},
        )
        self.post_form(
            "/applications",
            data={
                "company": "Exemple",
                "position": "Data Analyst",
                "job_description": "Python et SQL.",
            },
        )
        with candidatures_app.app.app_context():
            application_id = candidatures_app.get_db().execute(
                "SELECT id FROM applications"
            ).fetchone()["id"]

        with patch("app.generate_with_copilot", return_value="PROFIL\nAnalyste.") as generate:
            response = self.post_form(
                f"/applications/{application_id}/draft",
                data={"kind": "cv", "provider": "copilot"},
            )
            self.assertEqual(response.status_code, 302)
            generate.assert_not_called()

            response = self.post_form(
                f"/applications/{application_id}/draft",
                data={
                    "kind": "cv",
                    "provider": "copilot",
                    "allow_cloud": "yes",
                },
            )
        self.assertEqual(response.status_code, 302)
        generate.assert_called_once()
        with candidatures_app.app.app_context():
            self.assertEqual(
                candidatures_app.get_application(application_id)["cv_draft"],
                "PROFIL\nAnalyste.",
            )

    def test_empty_copilot_draft_is_not_saved(self):
        self.post_form("/profile", data={"resume_source": "SQL et Python."})
        self.post_form("/applications", data={
            "company": "Exemple", "position": "Data Analyst",
            "job_description": "SQL et Python.",
        })
        with candidatures_app.app.app_context():
            application_id = candidatures_app.get_db().execute(
                "SELECT id FROM applications"
            ).fetchone()["id"]
        with patch("app.generate_with_copilot", return_value=""):
            response = self.post_form(
                f"/applications/{application_id}/draft",
                data={"kind": "cv", "provider": "copilot", "allow_cloud": "yes"},
            )
        self.assertEqual(response.status_code, 302)
        with candidatures_app.app.app_context():
            self.assertEqual(
                candidatures_app.get_application(application_id)["cv_draft"], ""
            )
        page = self.client.get(f"/?selected={application_id}")
        self.assertIn(b"Copilot a renvoy", page.data)
        self.assertIn(b"Aucun brouillon", page.data)

    def test_style_examples_guide_qwen_only(self):
        self.post_form("/profile", data={"resume_source": "Analyste, Python."})
        self.post_form("/applications", data={
            "company": "Exemple", "position": "Data Analyst", "job_description": "Python."})
        with candidatures_app.app.app_context():
            application_id = candidatures_app.get_db().execute(
                "SELECT id FROM applications").fetchone()["id"]
        good = "PROFIL\nAnalyste rigoureux.\n" + "ligne\n" * 600
        with patch("app.generate_with_copilot", return_value=good):
            self.post_form(f"/applications/{application_id}/draft", data={
                "kind": "cv", "provider": "copilot", "allow_cloud": "yes"})
        self.post_form(f"/applications/{application_id}/example", data={"kind": "cv"})
        self.post_form(f"/applications/{application_id}/example", data={"kind": "cv"})
        with patch(
            "app.generate_with_copilot",
            return_value="Madame, Monsieur,\nVotre offre m'intéresse.\nJe vous prie d'agréer.",
        ):
            self.post_form(f"/applications/{application_id}/draft", data={
                "kind": "letter", "provider": "copilot", "allow_cloud": "yes"})
        self.post_form(f"/applications/{application_id}/example", data={"kind": "letter"})
        with candidatures_app.app.app_context():
            examples = candidatures_app.get_style_examples()
            self.assertEqual(len(examples), 2)
            application = candidatures_app.get_application(application_id)
            prompt = candidatures_app.build_prompt(
                "cv", candidatures_app.get_profile(), application, (), examples)
            self.assertIn("EXEMPLES DE CV VALIDÉS", prompt)
            self.assertIn("Analyste rigoureux", prompt)
            self.assertNotIn("Votre offre m'intéresse", prompt)
            self.assertLess(len(prompt) - len(candidatures_app.build_prompt(
                "cv", candidatures_app.get_profile(), application)), 2500)
            letter_prompt = candidatures_app.build_prompt(
                "letter", candidatures_app.get_profile(), application, (), examples)
            self.assertIn("EXEMPLES DE LETTRES DE MOTIVATION VALIDÉS", letter_prompt)
            self.assertIn("Votre offre m'intéresse", letter_prompt)
            self.assertNotIn("EXEMPLES DE CV VALIDÉS", letter_prompt)
            english_letter_prompt = candidatures_app.build_prompt(
                "letter", candidatures_app.get_profile(), application, (), examples, "en")
            self.assertIn("Votre offre m'intéresse", english_letter_prompt)

        with patch("app.generate_with_ollama", return_value="PROFIL\nOk.") as ollama:
            self.post_form(f"/applications/{application_id}/draft", data={"kind": "cv"})
        self.assertIn("Analyste rigoureux", ollama.call_args.args[0])
        self.assertEqual(ollama.call_args.kwargs["num_ctx"], candidatures_app.OLLAMA_CONTEXT_WITH_EXAMPLES)

        with patch("app.generate_with_ollama", return_value="Madame, Monsieur.\nCordialement.") as ollama:
            self.post_form(f"/applications/{application_id}/draft", data={
                "kind": "letter", "language": "en"})
        self.assertIn("Votre offre m'intéresse", ollama.call_args.args[0])
        self.assertEqual(ollama.call_args.kwargs["num_ctx"], candidatures_app.OLLAMA_CONTEXT_WITH_EXAMPLES)

        with patch("app.generate_with_copilot", return_value="Madame, Monsieur.\nCordialement.") as copilot:
            self.post_form(f"/applications/{application_id}/draft", data={
                "kind": "letter", "provider": "copilot", "allow_cloud": "yes"})
        self.assertNotIn("EXEMPLES", copilot.call_args.args[0])

        for example in examples:
            self.post_form(f"/style-examples/{example['id']}/delete", data={})
        with candidatures_app.app.app_context():
            self.assertEqual(candidatures_app.get_style_examples(), [])

    def test_free_api_uses_multiple_saved_cv_examples_and_requested_language(self):
        self.post_form("/profile", data={"resume_source": "Data analyst, Python."})
        self.post_form("/applications", data={
            "company": "Exemple", "position": "Data Analyst",
            "job_description": "Analyser des données avec Python.",
        })
        with candidatures_app.app.app_context():
            application_id = candidatures_app.get_db().execute(
                "SELECT id FROM applications"
            ).fetchone()["id"]
            database = candidatures_app.get_db()
            for index in range(1, 5):
                database.execute(
                    """INSERT INTO style_examples (kind, label, content, created_at)
                       VALUES ('cv', ?, ?, ?)""",
                    (f"CV {index}", f"Validated CV example {index}", f"2026-01-0{index}"),
                )
            database.execute(
                """INSERT INTO style_examples (kind, label, content, created_at)
                   VALUES ('letter', 'Letter', 'Validated letter example', '2026-01-05')"""
            )
            database.commit()

        with patch("app.generate_with_free_api", return_value="PROFILE\nData analyst.") as generate:
            response = self.post_form(
                f"/applications/{application_id}/draft",
                data={
                    "kind": "cv", "provider": "api", "allow_cloud": "yes", "language": "en",
                },
            )
        self.assertEqual(response.status_code, 302)
        prompt = generate.call_args.args[0]
        self.assertIn("Validated CV example 4", prompt)
        self.assertIn("Validated CV example 3", prompt)
        self.assertIn("Validated CV example 2", prompt)
        self.assertNotIn("Validated CV example 1", prompt)
        self.assertNotIn("Validated letter example", prompt)
        self.assertIn("Respecte strictement la langue demandée", prompt)
        self.assertIn("reproduis au plus près la structure de l'exemple", prompt)

    def test_openrouter_truncated_response_is_not_saved_as_cv(self):
        self.post_form("/profile", data={"resume_source": "Data analyst, Python."})
        self.post_form("/applications", data={
            "company": "Exemple",
            "position": "Data Scientist",
            "job_description": "Classify activities from smartphone sensors.",
        })
        with candidatures_app.app.app_context():
            application_id = candidatures_app.get_db().execute(
                "SELECT id FROM applications"
            ).fetchone()["id"]

        response_body = json.dumps({
            "model": "provider/model",
            "choices": [{
                "message": {
                    "content": (
                        "PROFILE\nData analyst.\nPROJECTS\n"
                        "HUMAN ACTIVITY RECOGNITION FROM SMARTPHONE SENSORS\n"
                        "Personal project\n"
                        "• Comparative classification of physical activities "
                        "(walking, stairs, sitting"
                    )
                },
                "finish_reason": "length",
            }],
        }).encode()
        api_response = Mock()
        api_response.__enter__ = Mock(return_value=api_response)
        api_response.__exit__ = Mock(return_value=False)
        api_response.read.return_value = response_body
        with (
            patch.dict("os.environ", {"LLM_API_KEY": "test-key"}),
            patch.object(candidatures_app, "FREE_API_MODELS", ["openrouter/free"]),
            patch("app.urlopen", return_value=api_response),
        ):
            result = self.post_form(
                f"/applications/{application_id}/draft",
                data={
                    "kind": "cv",
                    "provider": "api",
                    "allow_cloud": "yes",
                    "language": "en",
                },
            )

        self.assertEqual(result.status_code, 302)
        with candidatures_app.app.app_context():
            application = candidatures_app.get_application(application_id)
            self.assertEqual(application["cv_draft"], "")

    def test_index_shows_keyword_gap_for_selected_offer(self):
        self.post_form("/profile", data={"resume_source": "Data analyst, Python, SQL."})
        self.post_form("/applications", data={
            "company": "Exemple", "position": "Data Analyst",
            "job_description": "Python, SQL et Snowflake exigés.",
        })

        html = self.client.get("/").get_data(as_text=True)

        self.assertIn("Repérage lexical", html)
        self.assertIn("Mots-clés documentés · 67 %", html)
        self.assertIn("Snowflake", html)

    def test_application_hook_is_saved_and_included_in_cv_prompt(self):
        self.post_form("/profile", data={"resume_source": "Data analyst, Python, SQL."})
        self.post_form("/applications", data={
            "company": "Exemple", "position": "Data Analyst",
            "job_description": "Python et SQL.",
        })
        with candidatures_app.app.app_context():
            application_id = candidatures_app.get_db().execute(
                "SELECT id FROM applications"
            ).fetchone()["id"]

        response = self.post_form(
            f"/applications/{application_id}/hook",
            data={"target_hook": "Data Analyst orienté analyse statistique et décision."},
        )

        self.assertEqual(response.status_code, 302)
        with candidatures_app.app.app_context():
            application = candidatures_app.get_application(application_id)
            prompt = candidatures_app.build_prompt(
                "cv", candidatures_app.get_profile(), application, language="fr"
            )

        self.assertEqual(
            application["target_hook"],
            "Data Analyst orienté analyse statistique et décision.",
        )
        self.assertIn("Data Analyst orienté analyse statistique et décision.", prompt)
        self.assertIn("Accroche proposée ou validée par le candidat", prompt)

    def test_application_hook_suggestions_are_generated_and_shown(self):
        base_cv = (
            "PROFIL\nAnalyste de données orienté modélisation statistique.\n"
            "EXPERIENCES PROFESSIONNELLES\nData Analyst\nExemple SA\n"
            "- J'ai analysé des données avec Python et SQL.\n"
            "Compétences : Python, SQL\n"
            "FORMATION\nMaster en statistique | Université Exemple | 2024 - 2026"
        )
        self.post_form("/profile", data={"resume_source": base_cv, "base_cv": base_cv})
        self.post_form("/applications", data={
            "company": "Exemple", "position": "Data Analyst",
            "job_description": "Analyser des données avec Python et SQL.",
        })
        with candidatures_app.app.app_context():
            application_id = candidatures_app.get_db().execute(
                "SELECT id FROM applications"
            ).fetchone()["id"]
            project_id = candidatures_app.get_db().execute(
                "SELECT id FROM projects WHERE title LIKE 'Tableau de bord Power BI%'"
            ).fetchone()["id"]
        self.post_form(
            f"/applications/{application_id}/projects",
            data={"project_ids": [str(project_id)], "primary_project_id": str(project_id)},
        )

        with patch("app.generate_with_ollama") as generate:
            response = self.post_form(
                f"/applications/{application_id}/hooks/suggest", data={"language": "fr"}
            )

        self.assertEqual(response.status_code, 302)
        generate.assert_not_called()
        with candidatures_app.app.app_context():
            application = candidatures_app.get_application(application_id)
            suggestions = json.loads(application["hook_suggestions"])
            self.assertEqual(len(suggestions), 3)
            self.assertTrue(any("Data Analyst" in suggestion for suggestion in suggestions))
            self.assertTrue(any("Python" in suggestion and "SQL" in suggestion for suggestion in suggestions))
            self.assertTrue(all("J'ai" not in suggestion and "Ai " not in suggestion and "Je " not in suggestion for suggestion in suggestions))
            self.assertTrue(all(not suggestion.startswith("Suis ") for suggestion in suggestions))

        html = self.client.get(f"/?selected={application_id}").get_data(as_text=True)
        self.assertIn(suggestions[0], html)
        self.assertIn("Choisir cette accroche", html)
        self.assertIn("Proposer 3 accroches avec Copilot", html)
        self.assertIn("J’accepte d’envoyer mon CV de base", html)
        self.post_form(
            f"/applications/{application_id}/hook",
            data={"target_hook": suggestions[0]},
        )
        with patch("app.generate_with_ollama") as generate:
            response = self.post_form(
                f"/applications/{application_id}/draft/from-base", data={}
            )
        self.assertEqual(response.status_code, 302)
        generate.assert_not_called()
        with candidatures_app.app.app_context():
            cv_draft = candidatures_app.get_application(application_id)["cv_draft"]
        self.assertIn(suggestions[0], cv_draft)

    def test_hook_suggestions_are_concise_relevant_and_nonredundant(self):
        base_cv = (
            "PROFIL\nAnalyste Data & IA - Data Analyst formé en data sciences et en ingénierie statistique. "
            "Expérience en analyse décisionnelle, reporting et valorisation de données dans des contextes industriels.\n"
            "EXPERIENCES PROFESSIONNELLES\nDATA ANALYST & BI SPECIALIST\nParker Aerospace\n"
            "- Prévoir les ventes de six sites : extraction et jointures SQL sur DB2, comparaison d'un réseau de neurones (PyTorch), de Gradient Boosting et d'une régression pénalisée.\n"
            "Compétences : SQL, DB2, PyTorch\n"
            "COMPETENCES TECHNIQUES\nPower BI, Python, SQL, PyTorch"
        )
        application = {
            "position": "Analyste Data & IA",
            "company": "Parker Aerospace",
            "location": "",
            "job_description": "Analyse décisionnelle, reporting, SQL, Power BI et PyTorch.",
        }
        experiences = candidatures_app.parse_base_experiences(base_cv)
        suggestions = candidatures_app.build_base_hook_suggestions(
            application,
            base_cv,
            experiences,
            [{
                "title": "Tableau de bord Power BI - transactions en Inde",
                "summary": "Rapport interactif orienté métier pour explorer les montants de transactions.",
                "description": "",
                "skills": "Power BI",
                "keywords": "reporting",
                "highlights": "",
                "slug": "tableau-de-bord-power-bi-transactions",
            }],
        )

        self.assertEqual(len(suggestions), 3)
        self.assertEqual(len(set(suggestions)), 3)
        self.assertTrue(all(len(suggestion.split()) <= 35 for suggestion in suggestions))
        self.assertTrue(all("|" not in suggestion for suggestion in suggestions))
        self.assertTrue(all(suggestion.endswith((".", "!", "?")) for suggestion in suggestions))
        self.assertFalse(any("Projet pertinent :" in suggestion for suggestion in suggestions))
        self.assertNotIn("Analyste Data & IA - Data Analyst", suggestions[0])
        self.assertFalse(any("six sites" in suggestion.lower() for suggestion in suggestions))
        self.assertIn("SQL", " ".join(suggestions))
        self.assertIn("Power BI", " ".join(suggestions))
        self.assertTrue(any("Data Analyst & BI Specialist" in suggestion for suggestion in suggestions))
        self.assertTrue(any("Tableau de bord Power BI" in suggestion for suggestion in suggestions))

    def test_copilot_hook_suggestions_require_consent_and_use_the_offer(self):
        base_cv = (
            "PROFIL\nData Analyst formé en statistique.\n"
            "EXPERIENCES PROFESSIONNELLES\nData Analyst\nExemple SA\n"
            "- Ai analysé des données avec Python et SQL.\n"
            "Compétences : Python, SQL"
        )
        self.post_form("/profile", data={"resume_source": base_cv, "base_cv": base_cv})
        self.post_form("/applications", data={
            "company": "Exemple", "position": "Data Analyst",
            "job_description": "Analyse de données avec Python et SQL.",
        })
        with candidatures_app.app.app_context():
            application_id = candidatures_app.get_db().execute(
                "SELECT id FROM applications"
            ).fetchone()["id"]

        with patch("app.generate_with_copilot") as copilot:
            self.post_form(
                f"/applications/{application_id}/hooks/suggest",
                data={"provider": "copilot"},
            )
        copilot.assert_not_called()
        with candidatures_app.app.app_context():
            application = candidatures_app.get_application(application_id)
            self.assertEqual(json.loads(application["hook_suggestions"]), [])

        generated = (
            "1. Data Analyst formé en statistique, maîtrise Python et SQL.\n"
            "2. Ai analysé des données avec Python et SQL.\n"
            "3. Ai construit un tableau de bord interactif avec Power BI."
        )
        with patch("app.generate_with_copilot", return_value=generated) as copilot:
            response = self.post_form(
                f"/applications/{application_id}/hooks/suggest",
                data={"provider": "copilot", "allow_cloud": "yes"},
            )

        self.assertEqual(response.status_code, 302)
        prompt = copilot.call_args.args[0]
        self.assertIn("Analyse de données avec Python et SQL", prompt)
        self.assertIn("Data Analyst formé en statistique", prompt)
        with candidatures_app.app.app_context():
            suggestions = json.loads(
                candidatures_app.get_application(application_id)["hook_suggestions"]
            )
        self.assertEqual(len(suggestions), 3)
        self.assertTrue(all("|" not in suggestion and "J'ai" not in suggestion and "Ai " not in suggestion for suggestion in suggestions))

    def test_spontaneous_application_without_offer_ranks_projects_and_builds_prompt(self):
        self.post_form("/profile", data={"resume_source": "Statisticien, R, analyse de survie."})
        self.post_form("/applications", data={
            "company": "Laboratoire Exemple", "position": "Biostatisticien",
            "job_description": "", "spontaneous_domain": "biostatistique",
        })
        with candidatures_app.app.app_context():
            application = candidatures_app.get_db().execute(
                "SELECT * FROM applications"
            ).fetchone()
            self.assertTrue(candidatures_app.is_spontaneous(application["job_description"]))
            slugs = {
                project["slug"] for project in candidatures_app.get_projects()
            }
            ranked = candidatures_app.rank_projects(
                application["job_description"], candidatures_app.get_projects()
            )
            prompt = candidatures_app.build_prompt(
                "letter", candidatures_app.get_profile(), application, language="fr"
            )

        self.assertTrue({"detection-qtl-r", "inference-reseau", "challenge-qrt"} <= slugs)
        self.assertEqual(ranked[0]["match_score"], 100)
        self.assertIn("CANDIDATURE SPONTANEE", prompt)
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn("Repérage lexical", html)
        self.assertNotIn("disabled>Générer le brouillon", html)

    def test_offer_text_wins_over_spontaneous_domain(self):
        self.post_form("/applications", data={
            "company": "Exemple", "position": "Data Analyst",
            "job_description": "Offre réelle : Power BI.", "spontaneous_domain": "biostatistique",
        })
        with candidatures_app.app.app_context():
            application = candidatures_app.get_db().execute(
                "SELECT * FROM applications"
            ).fetchone()
        self.assertEqual(application["job_description"], "Offre réelle : Power BI.")

    def test_cv_domain_recommendation_prioritizes_title_and_detects_ambiguity(self):
        recommend = candidatures_app.recommend_cv_domain
        self.assertEqual(recommend("Data Scientist", "Power BI, reporting et SQL"), "datascience")
        self.assertEqual(recommend("Data Analyst", "Python, machine learning"), "bi")
        self.assertEqual(recommend("Biostatisticien", "analyse de données de santé"), "biostat")
        self.assertEqual(recommend("Data Scientist en océanographie", "Python"), "ocean")
        self.assertEqual(recommend("Statisticien en bioinformatique", "Python"), "biostat")
        self.assertEqual(recommend("Statisticien", "modélisation"), "statistics")
        self.assertEqual(recommend("Ingénieur", "océanographie et données marines"), "ocean")
        self.assertIsNone(recommend("Ingénieur", "Python et SQL"))
        self.assertIsNone(recommend("Data Analyst et Data Scientist", ""))

    def test_domain_templates_are_readable_as_cv_sections(self):
        templates = candidatures_app.load_cv_domain_templates()
        self.assertEqual(set(templates), set(candidatures_app.CV_DOMAIN_TEMPLATES))
        for content in templates.values():
            self.assertIn("PROFIL\n", content)
            self.assertIn("EXPERIENCES PROFESSIONNELLES\n", content)
            self.assertEqual(len(candidatures_app.parse_base_experiences(content)), 4)
            self.assertNotIn("**", content)
        self.assertIn("Microsoft Forms", templates["bi"])
        self.assertIn("mars 2026", templates["biostat"])

    def test_missing_domain_templates_fall_back_only_for_automatic_selection(self):
        application = {"position": "Data Analyst", "job_description": "Power BI"}
        missing = Path(self.temp_dir.name) / "missing.md"
        with patch.object(candidatures_app, "CV_DOMAIN_FILE", missing):
            self.assertEqual(candidatures_app.resolve_cv_domain_template(application, "auto"), "")
            self.assertIsNone(candidatures_app.resolve_cv_domain_template(application, "bi"))

    def test_domain_cv_selection_builds_selected_template_and_respects_experience_choices(self):
        base = (
            "PROFIL\nProfil général.\nEXPERIENCES PROFESSIONNELLES\n"
            "Data Analyst 04/2026 - 09/2026\nParker Aerospace\n- Rapports.\n"
            "Data Analyst 10/2025 - 03/2026\nUniversité d'Angers\n- Analyses.\n"
            "Data Scientist 03/2025 - 09/2025\nPOKAPOK & IMT Atlantique\n- Modèles.\n"
            "Statisticien 02/2021 - 08/2022\nKara Ville - CDI\n- Budgets.\n"
            "FORMATION\nMaster Data Sciences"
        )
        self.post_form("/profile", data={"resume_source": base, "base_cv": base})
        self.post_form("/applications", data={
            "company": "Exemple", "position": "Data Analyst", "job_description": "Power BI et reporting",
        })
        with candidatures_app.app.app_context():
            application = candidatures_app.get_db().execute("SELECT * FROM applications").fetchone()
            application_id = application["id"]
            choices = candidatures_app.ensure_application_experience_choices(application, base)
            selected = [choice["experience_key"] for choice in choices if "Parker" not in choice["organisation"]]
            candidatures_app.save_application_experience_selection(application, choices, selected)

        page = self.client.get(f"/?selected={application_id}").get_data(as_text=True)
        self.assertIn("Automatique : Data Analyst / BI", page)
        self.post_form(f"/applications/{application_id}/draft/from-base", {"cv_domain": "auto"})
        with candidatures_app.app.app_context():
            draft = candidatures_app.get_application(application_id)["cv_draft"]
        self.assertIn("Curieux et agile", draft)
        self.assertNotIn("Parker Aerospace", draft)
        self.assertIn("POKAPOK", draft)

        self.post_form(f"/applications/{application_id}/draft/from-base", {"cv_domain": "biostat"})
        with candidatures_app.app.app_context():
            draft = candidatures_app.get_application(application_id)["cv_draft"]
        self.assertIn("génétique statistique", draft)
        self.assertNotIn("Curieux et agile", draft)

    def test_model_generation_receives_chosen_domain_cv(self):
        base = "PROFIL\nProfil général.\nEXPERIENCES PROFESSIONNELLES\nAnalyste\nParker Aerospace\n- Rapports."
        self.post_form("/profile", data={"resume_source": base, "base_cv": base})
        self.post_form("/applications", data={
            "company": "Exemple", "position": "Data Scientist", "job_description": "Python et machine learning",
        })
        with candidatures_app.app.app_context():
            application_id = candidatures_app.get_db().execute("SELECT id FROM applications").fetchone()["id"]
        generated = "PROFIL\nProfil générique.\nEXPERIENCES PROFESSIONNELLES\nAnalyste\nParker Aerospace\n- Rapports."
        with patch("app.generate_with_free_api", return_value=generated) as model:
            self.post_form(f"/applications/{application_id}/draft", {
                "kind": "cv", "provider": "api", "allow_cloud": "yes", "language": "fr", "cv_domain": "bi",
            })
        self.assertIn("Microsoft Forms", model.call_args.args[0])
        self.assertIn("CV ciblé choisi", model.call_args.args[0])
        with candidatures_app.app.app_context():
            draft = candidatures_app.get_application(application_id)["cv_draft"]
        self.assertIn("Curieux et agile", draft)

    def test_profile_variant_is_chosen_from_offer_and_hidden_from_cv(self):
        base = (
            "PROFIL\nProfil général.\nEXPERIENCES PROFESSIONNELLES\nAnalyste, Acme, Avr 2024 - Sep 2024\n- Rapports.\n"
            "PROFILS ALTERNATIFS\nbiostatistique : Profil biostatistique.\ndata-analyst : Profil BI.\n"
        )
        text, variants = candidatures_app.split_profile_variants(base)
        self.assertNotIn("ALTERNATIFS", text)
        self.assertEqual(set(variants), {"biostatistique", "data-analyst"})
        self.assertEqual(
            candidatures_app.choose_profile_variant(variants, "Analyse de survie, essais cliniques, R, SAS"),
            "Profil biostatistique.",
        )
        self.assertEqual(
            candidatures_app.choose_profile_variant(variants, "Power BI, DAX, tableaux de bord"),
            "Profil BI.",
        )
        field_variants = {
            "oceanographie": "Profil océanographique.",
            "aerospace": "Profil aérospatial.",
            "biostatistique": "Profil santé.",
        }
        self.assertEqual(
            candidatures_app.choose_profile_variant(
                field_variants,
                "Ingénieur statisticien en océanographie, données océaniques et Copernicus Marine",
            ),
            "Profil océanographique.",
        )
        self.assertEqual(
            candidatures_app.choose_profile_variant(
                field_variants,
                "Statisticien données aéronautiques, fiabilité des avions",
            ),
            "Profil aérospatial.",
        )
        self.assertEqual(
            candidatures_app.choose_profile_variant(
                {"oceanographie": "Profil océanographique."},
                "Analyse de NetCDF avec xarray et données marines",
            ),
            "Profil océanographique.",
        )
        self.assertEqual(
            candidatures_app.choose_profile_variant(
                {"data-analyst": "Profil Data Analyst.", "data-engineering": "Profil Data Engineer."},
                "Data Engineer, intégration de données, ETL et SQL",
            ),
            "Profil Data Engineer.",
        )
        self.assertIsNone(candidatures_app.choose_profile_variant(variants, "Boulanger"))
        draft = candidatures_app.apply_profile_variant(text, "Profil BI.")
        self.assertIn("Profil BI.", draft)
        self.assertNotIn("Profil général.", draft)
        self.assertIn("Acme", draft)

    def test_model_generated_cv_uses_offer_specific_validated_profile_variant(self):
        base_cv = (
            "PROFIL\nProfil général centré sur la génétique.\n"
            "EXPERIENCES PROFESSIONNELLES\nStatisticien, Exemple\n- Analyse statistique.\n"
            "PROFILS ALTERNATIFS\n"
            "oceanographie : Statisticien orienté vers l'analyse de données océaniques et la prévision environnementale.\n"
            "aerospace : Analyste de données appliqué aux systèmes aéronautiques et à la fiabilité industrielle.\n"
            "biostatistique : Statisticien en santé, analyse de survie et génétique statistique.\n"
        )
        self.post_form("/profile", data={
            "resume_source": (
                "Master en Ingénierie Statistique. Expérience en analyse de données "
                "océanographiques et en prévision environnementale."
            ),
            "base_cv": base_cv,
        })
        self.post_form("/applications", data={
            "company": "Institut océanographique",
            "position": "Ingénieur statisticien en océanographie",
            "job_description": (
                "Analyse de données océaniques, océanographie physique, Copernicus Marine."
            ),
        })
        with candidatures_app.app.app_context():
            application = candidatures_app.get_db().execute(
                "SELECT * FROM applications"
            ).fetchone()
            application_id = application["id"]
            prompt = candidatures_app.build_prompt(
                "cv",
                candidatures_app.get_profile(),
                application,
                language="fr",
            )
        self.assertIn("profil alternatif déjà validé", prompt.lower())
        self.assertIn("données océaniques", prompt.lower())

        generated_cv = (
            "PROFIL\nTitulaire d’un Master en Ingénierie Statistique, spécialisé "
            "en génétique statistique.\n"
            "EXPERIENCES PROFESSIONNELLES\nStatisticien, Exemple\n- Analyse statistique.\n"
        )
        with patch("app.generate_with_free_api", return_value=generated_cv):
            response = self.post_form(
                f"/applications/{application_id}/draft",
                data={"kind": "cv", "provider": "api", "allow_cloud": "yes", "language": "fr"},
            )
        self.assertEqual(response.status_code, 302)
        with candidatures_app.app.app_context():
            saved_cv = candidatures_app.get_application(application_id)["cv_draft"]
        self.assertIn("données océaniques", saved_cv)
        self.assertNotIn("génétique statistique", saved_cv)

    def test_cv_built_from_base_without_model_and_manual_edit_is_saved(self):
        base = (
            "PROFIL\nStatisticien orienté données.\n"
            "EXPERIENCES PROFESSIONNELLES\nDATA SCIENTIST\nPOKAPOK\n- Modélisation prédictive.\n"
            "Compétences : Python, Docker\nFORMATION\nMaster Data Sciences | Angers Universités | 2025 - 2026"
        )
        self.post_form("/profile", data={"resume_source": "x", "base_cv": base})
        self.post_form("/applications", data={
            "company": "Exemple", "position": "Data Scientist", "job_description": "Docker et Python.",
        })
        with candidatures_app.app.app_context():
            application_id = candidatures_app.get_db().execute(
                "SELECT id FROM applications"
            ).fetchone()["id"]
        self.post_form(
            f"/applications/{application_id}/hook",
            data={"target_hook": "Data Scientist orienté modélisation prédictive."},
        )
        with patch("app.generate_with_ollama") as model:
            response = self.post_form(f"/applications/{application_id}/draft/from-base", data={})
        self.assertEqual(response.status_code, 302)
        model.assert_not_called()
        with candidatures_app.app.app_context():
            draft = candidatures_app.get_application(application_id)["cv_draft"]
        self.assertIn("Data Scientist orienté modélisation prédictive.", draft)
        self.assertIn("POKAPOK", draft)

        self.post_form(
            f"/applications/{application_id}/draft/save",
            data={"kind": "cv", "content": draft + "\nLANGUES\nFrançais"},
        )
        with candidatures_app.app.app_context():
            saved = candidatures_app.get_application(application_id)["cv_draft"]
        self.assertTrue(saved.endswith("Français"))

    def test_english_cv_does_not_replace_translated_project_with_french_source(self):
        self.post_form("/profile", data={"resume_source": "Data analyst, Python."})
        self.post_form("/applications", data={
            "company": "Exemple", "position": "Data Scientist",
            "job_description": "Build statistical models and data workflows.",
        })
        with candidatures_app.app.app_context():
            application = candidatures_app.get_db().execute(
                "SELECT * FROM applications"
            ).fetchone()
            application_id = application["id"]
            project = candidatures_app.get_db().execute(
                "SELECT id FROM projects WHERE slug = 'solarwatch'"
            ).fetchone()
            error = candidatures_app.save_application_project_selection(
                application, [str(project["id"])], str(project["id"])
            )
            self.assertIsNone(error)

        generated_cv = (
            "PROFILE\nData analyst.\n\nPROJECTS\nSolarWatch monitoring\n"
            "Personal project\n- Monitor photovoltaic performance.\n"
        )
        with patch("app.generate_with_free_api", return_value=generated_cv):
            response = self.post_form(
                f"/applications/{application_id}/draft",
                data={
                    "kind": "cv", "provider": "api", "allow_cloud": "yes", "language": "en",
                },
            )
        self.assertEqual(response.status_code, 302)
        with candidatures_app.app.app_context():
            saved_cv = candidatures_app.get_application(application_id)["cv_draft"]
        self.assertIn("Personal project", saved_cv)
        self.assertIn("Monitor photovoltaic performance.", saved_cv)
        self.assertNotIn("Projet personnel", saved_cv)

    def test_copilot_generator_uses_sdk_without_local_tools(self):
        from copilot.generated.session_events import AssistantMessageData

        calls = {}

        class FakeSession:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return None

            async def send_and_wait(self, prompt, timeout):
                calls["prompt"] = prompt
                calls["timeout"] = timeout
                return SimpleNamespace(
                    data=AssistantMessageData(content="Brouillon Copilot", message_id="test")
                )

        class FakeClient:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return None

            async def create_session(self, **kwargs):
                calls["session_options"] = kwargs
                return FakeSession()

        with patch("copilot.CopilotClient", return_value=FakeClient()):
            result = candidatures_app.generate_with_copilot("Prompt de test", 100)

        self.assertEqual(result, "Brouillon Copilot")
        self.assertEqual(calls["prompt"], "Prompt de test")
        self.assertEqual(calls["timeout"], candidatures_app.COPILOT_TIMEOUT)
        self.assertEqual(calls["session_options"]["available_tools"], [])
        self.assertFalse(calls["session_options"]["enable_config_discovery"])
        self.assertEqual(
            calls["session_options"]["on_permission_request"](None, None).kind,
            "reject",
        )

    def test_ollama_retries_after_transient_connection_error(self):
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=None)
        response.read.return_value = json.dumps(
            {"message": {"content": "OK"}}
        ).encode("utf-8")
        with patch(
            "app.urlopen",
            side_effect=[URLError(ConnectionRefusedError("refused")), response],
        ) as request:
            with patch("app.time.sleep"):
                result = candidatures_app.generate_with_ollama("test", max_tokens=20)
        self.assertEqual(result, "OK")
        self.assertEqual(request.call_count, 2)

    def test_ollama_uses_configured_remote_server(self):
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=None)
        response.read.return_value = json.dumps(
            {"message": {"content": "OK"}}
        ).encode("utf-8")

        with patch("app.OLLAMA_BASE_URL", "https://colab.example"), patch(
            "app.urlopen", return_value=response
        ) as request:
            result = candidatures_app.generate_with_ollama("test", max_tokens=20)

        sent_request = request.call_args.args[0]
        self.assertEqual(result, "OK")
        self.assertEqual(sent_request.full_url, "https://colab.example/api/chat")
        self.assertEqual(sent_request.get_method(), "POST")

    def test_ollama_status_checks_configured_remote_server(self):
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=None)
        response.read.return_value = json.dumps(
            {"models": [{"name": candidatures_app.MODEL_NAME}]}
        ).encode("utf-8")

        with patch("app.OLLAMA_BASE_URL", "https://colab.example"), patch(
            "app.urlopen", return_value=response
        ) as request:
            status = candidatures_app.ollama_status()

        self.assertTrue(status["ready"])
        self.assertEqual(request.call_args.args[0].full_url, "https://colab.example/api/tags")

    def test_french_cv_translates_english_degree_titles(self):
        result = candidatures_app.frenchify_degree_titles(
            "Master’s degree in Data Sciences\nMaster's degree in Engineering Statistics"
        )
        self.assertEqual(result, "Master Data Sciences\nMaster Engineering Statistics")

    def test_long_project_title_is_rendered_as_entry_header(self):
        title = "Classification de l’activité humaine à partir de capteurs de smartphone (Human Activity Recognition)"
        output = candidatures_app.latex_entries(
            [title, "Projet personnel", "- Résumé du projet.", "- Compétences : Python, SVM"],
            max_items=2, max_entries=1, max_header_chars=160,
        )
        self.assertTrue(output[0].startswith(r"\cventry"))
        self.assertIn("Projet personnel", output[0])
        self.assertTrue(any(line.startswith(r"\cvskills") for line in output))

    def test_hedged_project_phrases_are_removed(self):
        skills = (
            "Python, SVM, régression logistique, éventuellement un réseau de neurones "
            "(MLP, CNN 1D ou LSTM), PCA, matrice de confusion"
        )
        self.assertEqual(
            candidatures_app.remove_hedged_phrases(skills),
            "Python, SVM, régression logistique, PCA, matrice de confusion",
        )

    def test_ollama_timeout_does_not_repeat_long_generation(self):
        with patch("app.urlopen", side_effect=URLError(TimeoutError("timed out"))) as request:
            with self.assertRaisesRegex(RuntimeError, "modèle Ollama n'a pas terminé"):
                candidatures_app.generate_with_ollama("test", max_tokens=20)
        self.assertEqual(request.call_count, 1)

    def test_latex_export_rejects_unreadable_pdf_output(self):
        def write_invalid_pdf(*_args, **kwargs):
            (Path(kwargs["cwd"]) / "cv.pdf").write_bytes(b"not a PDF")
            return Mock()

        with patch("app.shutil.which", return_value="xelatex"), patch(
            "app.subprocess.run", side_effect=write_invalid_pdf
        ):
            with self.assertRaisesRegex(RuntimeError, "PDF compilé est illisible"):
                candidatures_app.compile_latex(r"\documentclass{article}\begin{document}CV\end{document}")

    def test_data_cv_docx_uses_candidate_and_role_not_board_name(self):
        profile = {
            "full_name": "Nom Exemple",
            "location": "Angers",
            "email": "test@example.com",
            "phone": "0600000000",
        }
        application = {"position": "Data Analyst"}
        source = "CV adapte - Hellowork\n**PROFIL**\nAnalyste de donnees.\nCOMPETENCES CLES\n- SQL"
        document = Document(
            io.BytesIO(candidatures_app.make_cv_docx(profile, application, source).getvalue())
        )
        visible_text = "\n".join(paragraph.text for paragraph in document.paragraphs)
        self.assertIn("Nom Exemple", visible_text)
        self.assertIn("DATA ANALYST", visible_text)
        self.assertIn("COMPETENCES CLES", visible_text)
        self.assertNotIn("CV adapte - Hellowork", visible_text)

    def test_cv_draft_removes_contact_details_added_by_document_layout(self):
        draft = (
            "PROFIL\nNom : Nom Exemple\nE-mail : nom@example.com\n"
            "Telephone : 0600000000\nLocalisation : Angers\n"
            "Analyste de donnees.\nCOMPETENCES CLES\n- SQL"
        )
        cleaned = candidatures_app.clean_cv_draft(draft)
        self.assertNotIn("Nom :", cleaned)
        self.assertNotIn("E-mail :", cleaned)
        self.assertNotIn("Localisation :", cleaned)
        self.assertIn("Analyste de donnees.", cleaned)

    def test_letter_prompt_demands_offer_specific_evidence_and_short_body(self):
        profile = {
            "full_name": "Nom Exemple", "email": "nom@example.com", "phone": "",
            "location": "Angers", "resume_source": "SQL et Power BI chez ACME.",
            "certifications": "Power BI Bootcamp : DAX, visualisation interactive\n"
                              "Working with SSH : administration Linux",
        }
        application = {
            "position": "Data Analyst", "company": "Exemple", "location": "",
            "job_description": "SQL, Power BI et suivi d'indicateurs.",
            "cv_draft": (
                "PROFILE\nData analyst with documented SQL and Power BI experience.\n"
                "PROFESSIONAL EXPERIENCE\nData Analyst\nACME\n"
                "- Produced operational indicators with SQL and Power BI."
            ),
        }
        prompt = candidatures_app.build_prompt("letter", profile, application)
        self.assertIn("entièrement en français", prompt)
        self.assertIn("exactement 4 paragraphes de prose et 140 à 180 mots", prompt)
        self.assertIn("N'ajoute ni demande d'entretien", prompt)
        self.assertIn("coller le texte de son choix", prompt)
        self.assertIn("il est la source de référence prioritaire et limite les faits utilisables", prompt)
        self.assertIn("ne le mentionne que s'il figure dans le CV adapté", prompt)
        self.assertIn("ne copie aucune phrase anglaise", prompt)
        self.assertIn("Power BI Bootcamp : DAX, visualisation interactive", prompt)
        self.assertIn("Working with SSH : administration Linux", prompt)
        self.assertIn("N'invente aucun fait", prompt)
        english_prompt = candidatures_app.build_prompt(
            "letter", profile, application, language="en"
        )
        self.assertIn("Use only English throughout the letter", english_prompt)
        self.assertIn("it is the controlling source for the letter", english_prompt)
        self.assertIn("Translate its descriptive title and details into English", english_prompt)
        self.assertIn("never call a professional project personal", english_prompt)
        self.assertIn("140 to 180 words total", english_prompt)

    def test_letter_uses_primary_selected_project_as_offer_evidence(self):
        self.post_form(
            "/profile",
            data={"resume_source": "Data analyst, Python, statistiques."},
        )
        self.post_form(
            "/applications",
            data={
                "company": "TotalEnergies",
                "position": "Ingénieur Data Solaire",
                "job_description": "Analyser la production photovoltaïque et prévoir l'énergie solaire.",
            },
        )
        with candidatures_app.app.app_context():
            application = candidatures_app.get_db().execute(
                "SELECT * FROM applications"
            ).fetchone()
            application_id = application["id"]
            projects = {
                row["slug"]: row
                for row in candidatures_app.get_projects()
                if row["slug"] in {"solarwatch", "mlops-breast-cancer"}
            }
            error = candidatures_app.save_application_project_selection(
                application,
                [str(projects["solarwatch"]["id"]), str(projects["mlops-breast-cancer"]["id"])],
                str(projects["solarwatch"]["id"]),
            )
            self.assertIsNone(error)

        generated_letter = (
            "Je candidate au poste proposé chez TotalEnergies.\n\n"
            "Mon parcours comprend des expériences de data et de statistiques.\n\n"
            "Mon projet personnel SolarWatch documente la surveillance photovoltaïque avec Python. "
            "Ces compétences répondent aux besoins du poste et me permettront de contribuer aux analyses.\n\n"
            "Je souhaite rejoindre vos équipes et contribuer à vos missions."
        )
        with patch("app.generate_with_ollama", return_value=generated_letter) as generate:
            response = self.post_form(
                f"/applications/{application_id}/draft",
                data={"kind": "letter", "provider": "ollama", "language": "fr"},
            )
        self.assertEqual(response.status_code, 302)
        prompt = generate.call_args.args[0]
        self.assertIn("Projet personnel principal choisi", prompt)
        self.assertIn("SolarWatch - surveillance de performance photovoltaïque", prompt)
        self.assertNotIn("Pipeline MLOps", prompt)
        with candidatures_app.app.app_context():
            letter = candidatures_app.get_application(application_id)["letter_draft"]
            self.assertIn("Mon projet personnel SolarWatch", letter)
            self.assertNotIn("en mettant en pratique Python, pandas, scikit-learn, PyTorch", letter)
            self.assertNotIn("Pipeline MLOps", letter)
            self.assertLess(
                letter.index("SolarWatch"),
                letter.index("Ces compétences répondent"),
            )

    def test_english_letter_does_not_inject_a_french_project_title(self):
        self.post_form("/profile", data={"resume_source": "Data analyst, Python."})
        self.post_form("/applications", data={
            "company": "Example",
            "position": "Data Analyst",
            "job_description": "Analyze photovoltaic performance.",
        })
        with candidatures_app.app.app_context():
            application = candidatures_app.get_db().execute(
                "SELECT * FROM applications"
            ).fetchone()
            application_id = application["id"]
            project = candidatures_app.get_db().execute(
                "SELECT id FROM projects WHERE slug = 'solarwatch'"
            ).fetchone()
            error = candidatures_app.save_application_project_selection(
                application, [str(project["id"])], str(project["id"])
            )
            self.assertIsNone(error)
            candidatures_app.get_db().execute(
                "UPDATE applications SET cv_draft = ? WHERE id = ?",
                (
                    "PROFILE\nData analyst.\nPROJECTS\nSolarWatch monitoring.\n"
                    "Personal project\n- Monitor photovoltaic performance with Python.",
                    application_id,
                ),
            )
            candidatures_app.get_db().commit()

        generated_letter = (
            "I am applying for the Data Analyst position because it involves photovoltaic analysis.\n\n"
            "My documented data analysis experience includes Python.\n\n"
            "My personal project on photovoltaic monitoring demonstrates this approach.\n\n"
            "I would be pleased to contribute to the team's analytical work."
        )
        with patch("app.generate_with_free_api", return_value=generated_letter):
            self.post_form(
                f"/applications/{application_id}/draft",
                data={
                    "kind": "letter",
                    "provider": "api",
                    "allow_cloud": "yes",
                    "language": "en",
                },
            )
        with candidatures_app.app.app_context():
            letter = candidatures_app.get_application(application_id)["letter_draft"]
        self.assertEqual(letter, generated_letter)
        self.assertNotIn("surveillance de performance photovoltaïque", letter)

    def test_offer_matching_uses_certifications_without_misrepresenting_them(self):
        profile = {
            "resume_source": "",
            "certifications": "AWS Certified Machine Learning - Specialty : machine learning",
        }
        offer = {
            "position": "Machine Learning Engineer",
            "company": "Exemple",
            "description": "Développer et évaluer des modèles de machine learning.",
        }
        with patch("app.generate_with_ollama", return_value="SCORE: 81\nRAISON: Machine learning.") as generate:
            score, reason = candidatures_app.score_offer(profile, offer)
        self.assertEqual(score, 81)
        self.assertEqual(reason, "Machine learning.")
        prompt = generate.call_args.args[0]
        self.assertIn("AWS Certified Machine Learning - Specialty", prompt)
        self.assertIn("ne les confonds pas avec une expérience professionnelle", prompt)

    def test_letter_generation_uses_enough_tokens_for_complete_body(self):
        self.post_form(
            "/applications",
            data={"company": "Exemple", "position": "Data Analyst", "job_description": "SQL"},
        )
        with candidatures_app.app.app_context():
            application_id = candidatures_app.get_db().execute(
                "SELECT id FROM applications"
            ).fetchone()["id"]
            candidatures_app.get_db().execute(
                "UPDATE profile SET resume_source = 'SQL chez ACME' WHERE id = 1"
            )
            candidatures_app.get_db().commit()
        with patch("app.generate_with_ollama", return_value="Paragraphe de test.") as generate:
            response = self.post_form(
                f"/applications/{application_id}/draft", data={"kind": "letter"}
            )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(generate.call_args.args[1], 600)

    def test_letter_generation_removes_automatic_interview_and_formal_closing(self):
        self.post_form("/profile", data={"resume_source": "SQL chez ACME."})
        self.post_form("/applications", data={
            "company": "Exemple", "position": "Data Analyst", "job_description": "SQL",
        })
        with candidatures_app.app.app_context():
            application_id = candidatures_app.get_db().execute(
                "SELECT id FROM applications"
            ).fetchone()["id"]
        response_body = (
            "Ma candidature correspond aux missions documentées.\n\n"
            "Je serai heureux de vous rencontrer lors d’un entretien.\n"
            "Je vous prie d’agréer, Madame, Monsieur, mes salutations distinguées."
        )
        with patch("app.generate_with_ollama", return_value=response_body):
            response = self.post_form(
                f"/applications/{application_id}/draft",
                data={"kind": "letter", "language": "fr"},
            )
        self.assertEqual(response.status_code, 302)
        with candidatures_app.app.app_context():
            saved = candidatures_app.get_application(application_id)["letter_draft"]
        self.assertIn("Ma candidature correspond", saved)
        self.assertNotIn("rencontrer", saved)
        self.assertNotIn("salutations distinguées", saved)

    def test_letter_pdf_has_french_letter_layout_without_cv_headings(self):
        self.post_form(
            "/applications",
            data={
                "company": "Hellowork",
                "position": "Data Scientist",
                "job_description": "Prevision de la demande et modelisation.",
            },
        )
        with candidatures_app.app.app_context():
            database = candidatures_app.get_db()
            database.execute(
                "UPDATE profile SET full_name = ?, location = ?, email = ?, postal_address = ? WHERE id = 1",
                ("Nom Exemple", "Rennes", "nom@example.com", "12 rue des Donnees\n49000 Angers"),
            )
            application = database.execute("SELECT id FROM applications").fetchone()
            application_id = application["id"]
            database.execute(
                "UPDATE applications SET company = ?, letter_draft = ?, company_address = ? WHERE id = ?",
                (
                    "Baker Tilly",
                    "Motivation Letter\n\nMadame/Monsieur,\n\nÀ PROPOS\n"
                    "J'ai analyse des donnees et construit des modeles.\n\n"
                    "Je vous remercie pour l’attention portée à ma candidature.",
                    "20 avenue Exemple\n49000 Angers",
                    application_id,
                ),
            )
            database.commit()

        response = self.client.get(f"/applications/{application_id}/download/letter/pdf")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "application/pdf")
        pdf_text = "\n".join(
            page.extract_text() or ""
            for page in PdfReader(io.BytesIO(response.data)).pages
        )
        self.assertIn("Nom Exemple", pdf_text)
        self.assertIn("Objet : Candidature au poste de Data Scientist", pdf_text)
        self.assertIn("Madame, Monsieur", pdf_text)
        self.assertIn("12 rue des Donnees", pdf_text)
        self.assertIn("Baker Tilly", pdf_text)
        self.assertIn("20 avenue Exemple", pdf_text)
        self.assertIn("Je vous remercie pour l’attention portée", pdf_text)
        self.assertNotIn("salutations distinguées", pdf_text)
        self.assertNotIn("rencontrer lors d’un entretien", pdf_text)
        self.assertGreaterEqual(pdf_text.count("Nom Exemple"), 2)
        self.assertNotIn("Motivation Letter", pdf_text)
        self.assertNotIn("A PROPOS", pdf_text)

    def test_cv_latex_escapes_special_characters_and_compiles(self):
        profile = {"full_name": "Jean & Co", "email": "a@b.fr", "phone": "0102", "location": "Lyon"}
        application = {"position": "Data_Analyst", "company": "X"}
        draft = (
            "PROFIL\nRigueur 100% \\input{secret} {x}\n"
            "EXPERIENCES PROFESSIONNELLES\nDATA ANALYST\nACME\n04/2026 - 09/2026\n- Dashboards #1\n"
        )
        source = candidatures_app.make_cv_latex(profile, application, draft)
        self.assertIn(r"Jean \& Co", source)
        self.assertIn(r"100\% \textbackslash{}input\{secret\} \{x\}", source)
        self.assertIn(r"\cventry{DATA ANALYST}{ACME}{04/2026 - 09/2026}", source)
        if candidatures_app.shutil.which("xelatex"):
            pdf_text = PdfReader(candidatures_app.compile_latex(source)).pages[0].extract_text()
            self.assertIn("Dashboards", pdf_text)

    def test_cv_latex_uses_single_dashes_and_preserves_links(self):
        profile = {"full_name": "Nom", "email": "", "phone": "", "location": ""}
        application = {"position": "Data Scientist — recherche", "company": "Exemple"}
        draft = (
            "PROFIL\nModélisation— analyse et prévision -- évaluation.\n"
            "EXPERIENCES PROFESSIONNELLES\nAnalyste 2025 – 2026\n"
            "Exemple — Paris\n- Analyse—modélisation.\n"
            "PROJETS\nModèle\n- Compétences : Python\n"
            "- À consulter : https://example.com/a--b\n"
            "FORMATION\n- Master ; Université ; 2023 – 2025\n"
        )
        source = candidatures_app.make_cv_latex(profile, application, draft)
        self.assertIn("DATA SCIENTIST - RECHERCHE", source)
        self.assertIn("Modélisation- analyse et prévision - évaluation.", source)
        self.assertIn(r"\cventry{Analyste}{Exemple - Paris}{2025 - 2026}", source)
        self.assertIn(r"\ifstrempty{#2}{}{ - #2}", source)
        self.assertIn("https://example.com/a--b", source)
        self.assertNotIn("—", source)
        self.assertNotIn("–", source)
        self.assertEqual(candidatures_app.normalize_dashes("Commande --option"), "Commande --option")
        if candidatures_app.shutil.which("xelatex"):
            pdf = PdfReader(candidatures_app.compile_latex(source))
            text = " ".join(page.extract_text() or "" for page in pdf.pages)
            self.assertNotIn("—", text)
            self.assertNotIn("–", text)
            uris = [annotation.get_object().get("/A", {}).get("/URI", "")
                    for page in pdf.pages for annotation in page.get("/Annots", [])]
            self.assertIn("https://example.com/a--b", uris)

    def test_cv_pdf_and_docx_use_single_dashes(self):
        profile = {"full_name": "Nom", "email": "", "phone": "", "location": ""}
        application = {"position": "Data Scientist — recherche", "company": "Exemple"}
        draft = (
            "EXPERIENCES PROFESSIONNELLES\nAnalyste 2025 – 2026\n"
            "Entreprise — Paris\n- Analyse—modélisation.\n"
            "FORMATION\nMaster 2023 – 2025\nUniversité\n"
        )
        pdf = PdfReader(candidatures_app.make_pdf(profile, application, draft, "cv"))
        text = " ".join(page.extract_text() or "" for page in pdf.pages)
        self.assertIn("DATA SCIENTIST - RECHERCHE", text)
        self.assertIn("Entreprise - Paris", text)
        self.assertIn("Master - Université", text)
        self.assertNotIn("—", text)
        self.assertNotIn("–", text)
        document = Document(candidatures_app.make_cv_docx(profile, application, draft))
        text = "\n".join(paragraph.text for paragraph in document.paragraphs)
        self.assertIn("Entreprise - Paris", text)
        self.assertNotIn("—", text)
        self.assertNotIn("–", text)

    def test_cv_prompt_and_layout_limit_experience_to_three_activities(self):
        profile = {
            "full_name": "Nom", "email": "", "phone": "", "location": "",
            "resume_source": "SQL, Python, Power BI",
        }
        application = {
            "position": "Data Analyst", "company": "Exemple",
            "location": "", "job_description": "SQL et Power BI.",
        }
        prompt = candidatures_app.build_prompt("cv", profile, application)
        self.assertIn("trois puces maximum", prompt)
        self.assertIn("les expériences documentées les plus pertinentes", prompt)
        draft = (
            "EXPERIENCES PROFESSIONNELLES\nDATA ANALYST\nACME\n2024 – 2025\n"
            "- Activité une\n- Activité deux\n- Activité trois\n- Activité quatre\n"
            "Compétences : SQL, Power BI\nCOMPETENCES CLES\n- Analyse statistique\n"
            "APTITUDES\n- Esprit d'équipe\n"
        )
        source = candidatures_app.make_cv_latex(profile, application, draft)
        self.assertIn(r"\item Activité une", source)
        self.assertIn(r"\item Activité deux", source)
        self.assertNotIn(r"\item Activité trois", source)
        self.assertNotIn(r"\item Activité quatre", source)
        self.assertNotIn(r"\cvsection{Compétences clés}", source)
        self.assertNotIn(r"\cvsection{Aptitudes}", source)

    def test_cv_layout_renders_compact_technical_skills(self):
        profile = {
            "full_name": "Nom",
            "email": "",
            "phone": "",
            "location": "",
        }
        application = {
            "position": "Data Scientist",
            "company": "Exemple",
            "job_description": "Python, SQL et Docker.",
        }
        draft = (
            "PROFIL\nData Scientist.\n"
            "COMPETENCES TECHNIQUES\n"
            "Data et BI : Python, SQL, Power BI\n"
            "Statistiques et ML : R, scikit-learn, PyTorch\n"
            "MLOps : Docker, MLflow, Azure DevOps\n"
        )

        source = candidatures_app.make_cv_latex(profile, application, draft)

        self.assertIn(r"\cvsection{Compétences techniques}", source)
        self.assertIn(r"Python", source)
        self.assertIn(r"SQL", source)
        self.assertIn(r"Docker", source)

    def test_cv_layout_wraps_long_experience_titles_before_dates(self):
        profile = {
            "full_name": "Nom",
            "email": "",
            "phone": "",
            "location": "",
        }
        application = {
            "position": "Data Scientist",
            "company": "Exemple",
            "job_description": "Statistiques.",
        }
        draft = (
            "EXPERIENCES PROFESSIONNELLES\n"
            "DATA ANALYST, GÉNÉTIQUE STATISTIQUE ET BIOINFORMATIQUE 10/2025 - 03/2026\n"
            "Université d'Angers\n"
            "- Analyse statistique.\n"
        )

        source = candidatures_app.make_cv_latex(profile, application, draft)

        self.assertIn(r"\begin{minipage}[t]{0.72\linewidth}\raggedright", source)
        self.assertIn(r"\begin{minipage}[t]{0.26\linewidth}\raggedleft", source)

    def test_cv_docx_has_readable_font_and_right_aligned_separate_dates(self):
        profile = {"full_name": "Nom", "email": "", "phone": "", "location": ""}
        draft = (
            "EXPERIENCES PROFESSIONNELLES\n"
            "Data Analyst avr. 2026 - sept. 2026\nParker Aerospace\n- Rapports.\n"
            "Statisticien fév. 2021 - août 2022\nKara Ville\n- Analyses.\n"
        )
        document = Document(candidatures_app.make_cv_docx(profile, {"position": "Analyste", "company": "X"}, draft))
        self.assertEqual(document.styles["Normal"].font.size.pt, 12)
        entries = [paragraph for paragraph in document.paragraphs if "\t" in paragraph.text]
        self.assertEqual(len(entries), 2)
        for paragraph in entries:
            self.assertEqual(paragraph.paragraph_format.space_before.pt, 8)
            self.assertEqual(paragraph.paragraph_format.tab_stops[0].alignment, candidatures_app.WD_TAB_ALIGNMENT.RIGHT)
        self.assertEqual(entries[0].text, "Data Analyst\tavr. 2026 - sept. 2026")

    def test_cv_layout_moves_stage_label_next_to_employer(self):
        profile = {
            "full_name": "Nom",
            "email": "",
            "phone": "",
            "location": "",
        }
        application = {"position": "Data Scientist", "company": "Exemple"}
        draft = (
            "EXPERIENCES PROFESSIONNELLES\n"
            "DATA SCIENTIST (STAGE) 03/2025 - 09/2025\n"
            "POKAPOK & IMT Atlantique\n"
            "- Conception de modèles MLP et RNN.\n"
        )

        source = candidatures_app.make_cv_latex(profile, application, draft)

        self.assertIn(
            r"\cventry{DATA SCIENTIST}{POKAPOK \& IMT Atlantique | Stage}{03/2025 - 09/2025}",
            source,
        )
        self.assertNotIn(r"\cventry{DATA SCIENTIST (STAGE)}", source)

    def test_cv_inline_employer_is_separated_from_job_and_dates(self):
        entries = candidatures_app.latex_entries([
            "Data Analyst & BI Specialist — Parker Aerospace (04/2026 – 09/2026)",
            "- Production des indicateurs.",
        ])
        self.assertIn(
            r"\cventry{Data Analyst \& BI Specialist}{Parker Aerospace}{04/2026 - 09/2026}",
            entries,
        )
        stage_entries = candidatures_app.latex_entries([
            "Data Scientist (stage) — POKAPOK (03/2025 – 09/2025)", "- Modélisation."
        ])
        self.assertIn(r"\cventry{Data Scientist}{POKAPOK | Stage}{03/2025 - 09/2025}", stage_entries)
        separate_entries = candidatures_app.latex_entries([
            "Data Scientist - stage 03/2025 - 09/2025", "POKAPOK", "- Modélisation."
        ])
        self.assertIn(r"\cventry{Data Scientist}{POKAPOK | Stage}{03/2025 - 09/2025}", separate_entries)

    def test_cv_inline_headers_are_sorted_and_rendered_in_each_format(self):
        profile = {"full_name": "Nom", "email": "", "phone": "", "location": ""}
        application = {"position": "Data Scientist", "company": "Exemple"}
        draft = (
            "EXPERIENCES PROFESSIONNELLES\n"
            "Data Scientist (stage) — POKAPOK (03/2025 – 09/2025)\n- Analyse.\n"
            "Data Analyst — Parker Aerospace (04/2026 – 09/2026)\n- Reporting.\n"
            "FORMATION\n- Master Data Sciences (2025 - 2026, Université d'Angers)\n"
        )
        sorted_draft = candidatures_app.sort_cv_experience_sections(draft)
        self.assertLess(sorted_draft.index("Parker"), sorted_draft.index("POKAPOK"))
        source = candidatures_app.make_cv_latex(profile, application, draft)
        self.assertIn(r"\cventry{Data Scientist}{POKAPOK | Stage}{03/2025 - 09/2025}", source)
        self.assertIn(r"\raggedright\textbullet\enspace", source)
        self.assertIn(r"\begin{itemize}\color{black}", source)
        document = Document(candidatures_app.make_cv_docx(profile, application, draft))
        text = "\n".join(paragraph.text for paragraph in document.paragraphs)
        self.assertIn("Data Scientist\t03/2025 - 09/2025\nPOKAPOK | Stage", text)
        self.assertEqual(document.styles["Normal"].font.color.rgb, candidatures_app.RGBColor(0, 0, 0))
        pdf = PdfReader(candidatures_app.make_pdf(profile, application, draft, "cv"))
        text = "\n".join(page.extract_text() for page in pdf.pages)
        self.assertLess(text.index("Parker Aerospace"), text.index("POKAPOK | Stage"))
        self.assertEqual(candidatures_app.pdf_styles(cv=True)["body"].textColor, candidatures_app.colors.black)

    def test_cv_exports_use_only_confirmed_contract_types(self):
        base = (
            "EXPERIENCES PROFESSIONNELLES\n"
            "Analyste (STAGE) 04/2026 - 09/2026\nParker Aerospace\n- Rapports.\n"
            "Statisticien 02/2021 - 08/2022\nKara Ville - CDI\n- Analyses.\n"
        )
        profile = {"full_name": "Nom", "email": "", "phone": "", "location": "", "base_cv": base}
        application = {"position": "Analyste", "company": "Exemple"}
        draft = (
            "EXPERIENCES PROFESSIONNELLES\n"
            "Analyste — Parker Aerospace (04/2026 – 09/2026)\n- Rapports.\n"
            "Statisticien fév. 2021 - août 2022\nKara Ville, Togo\n- Analyses.\n"
            "Chercheur 2020 - 2021\nAutre entreprise\n- Recherche.\n"
        )
        source = candidatures_app.make_cv_latex(profile, application, draft)
        self.assertIn(r"\cventry{Analyste}{Parker Aerospace | Stage}{04/2026 - 09/2026}", source)
        self.assertIn(r"\cventry{Statisticien}{Kara Ville, Togo | CDI}{fév. 2021 - août 2022}", source)
        self.assertIn(r"\cventry{Chercheur}{Autre entreprise}{2020 - 2021}", source)
        document = Document(candidatures_app.make_cv_docx(profile, application, draft))
        text = "\n".join(paragraph.text for paragraph in document.paragraphs)
        self.assertIn("Parker Aerospace | Stage", text)
        self.assertIn("Kara Ville, Togo | CDI", text)
        pdf = PdfReader(candidatures_app.make_pdf(profile, application, draft, "cv"))
        text = "\n".join(page.extract_text() for page in pdf.pages)
        self.assertIn("Parker Aerospace | Stage", text)
        self.assertIn("Kara Ville, Togo | CDI", text)

    def test_cv_hyphen_in_job_title_is_not_mistaken_for_employer(self):
        profile = {"full_name": "Nom", "email": "", "phone": "", "location": ""}
        application = {"position": "Biostatisticien", "company": "Exemple"}
        draft = (
            "EXPERIENCES PROFESSIONNELLES\n"
            "Data Analyst, génétique statistique - bioinformatique oct. 2025 - mars 2026\n"
            "Université d'Angers\n- Analyse génétique.\n"
        )
        document = Document(candidatures_app.make_cv_docx(profile, application, draft))
        text = "\n".join(paragraph.text for paragraph in document.paragraphs)
        self.assertIn("génétique statistique - bioinformatique\toct. 2025 - mars 2026\nUniversité d'Angers", text)
        pdf = PdfReader(candidatures_app.make_pdf(profile, application, draft, "cv"))
        text = "\n".join(page.extract_text() for page in pdf.pages)
        self.assertIn("génétique statistique - bioinformatique", text)
        self.assertIn("Université d'Angers", text)

    def test_cv_layout_uses_exact_a4_typography_and_entry_spacing(self):
        source = candidatures_app.make_cv_latex(
            {"full_name": "Nom", "email": "", "phone": "", "location": ""},
            {"position": "Data Analyst", "company": "Exemple"},
            "PROFIL\nAnalyste.",
        )

        self.assertIn(
            r"\usepackage[a4paper,left=1.2cm,right=1.2cm,"
            r"top=0.9cm,bottom=0.9cm]{geometry}",
            source,
        )
        self.assertIn(r"\setmainfont{Times New Roman}", source)
        self.assertIn(r"\fontsize{12.0}{15.0}\selectfont", source)
        self.assertIn(r"\fontsize{12}{14}\selectfont", source)
        self.assertIn(r"\fontsize{12.0}{14.2}\selectfont", source)
        self.assertIn(r"\newcommand{\cventry}[3]{\vspace{8.0pt}", source)

    def test_cv_contact_details_use_larger_font_without_changing_letter(self):
        profile = {
            "full_name": "Nom", "email": "nom@example.com", "phone": "+33123456789",
            "location": "Angers", "linkedin_url": "https://linkedin.com/in/example",
            "portfolio_url": "https://example.com",
        }
        source = candidatures_app.make_cv_latex(
            profile, {"position": "Statisticien", "company": "Exemple"}, "PROFIL\nStatisticien."
        )
        self.assertIn(r"{\fontsize{12}{14}\selectfont Angers", source)
        self.assertIn("LinkedIn", source)
        self.assertIn("Portfolio", source)
        self.assertEqual(candidatures_app.pdf_styles(cv=True)["contact"].fontSize, 12)
        self.assertEqual(candidatures_app.pdf_styles(cv=False)["contact"].fontSize, 9)

    def test_cv_prompt_requires_structured_entries_and_past_tense_bullets(self):
        prompt = candidatures_app.build_prompt(
            "cv",
            {
                "full_name": "Nom",
                "email": "",
                "phone": "",
                "location": "",
                "resume_source": "Python.",
            },
            {
                "position": "Data Analyst",
                "company": "Exemple",
                "location": "Caen",
                "job_description": "Python.",
            },
            language="fr",
        )

        self.assertIn("Ne mets jamais le contrat dans l'intitulé du poste", prompt)
        self.assertIn("INTITULÉ DU POSTE — DATES", prompt)
        self.assertIn("Entreprise — Ville | Type de contrat", prompt)
        self.assertIn("Diplôme — Établissement | Dates", prompt)
        self.assertIn("participe passé directement, sans pronom ni auxiliaire", prompt)
        self.assertIn("Aucun verbe à l'infinitif n'est autorisé", prompt)
        self.assertIn("Chaque puce d'expérience doit provenir exclusivement", prompt)
        self.assertIn("Pour Parker Aerospace, ne reprends aucun chiffre", prompt)
        self.assertIn("contract_type", candidatures_app.CV_ENTRY_SCHEMA[
            "properties"]["experiences"]["items"]["properties"]
        )

    def test_cv_parser_separates_contract_city_and_dates(self):
        parsed = candidatures_app.parse_base_experiences(
            "EXPERIENCES PROFESSIONNELLES\n"
            "DATA SCIENTIST (STAGE) 03/2025 - 09/2025\n"
            "POKAPOK - Paris\n"
            "- Analyse de données.\n"
            "Compétences : Python, SQL\n"
        )

        self.assertEqual(parsed[0]["title"], "DATA SCIENTIST")
        self.assertEqual(parsed[0]["company"], "POKAPOK")
        self.assertEqual(parsed[0]["city"], "Paris")
        self.assertEqual(parsed[0]["contract_type"], "Stage")
        self.assertEqual(parsed[0]["dates"], "03/2025 - 09/2025")

    def test_cv_layout_uses_readable_research_link(self):
        profile = {
            "full_name": "Nom",
            "email": "",
            "phone": "",
            "location": "",
        }
        application = {"position": "Statisticien", "company": "Exemple"}
        draft = (
            "TRAVAUX DE RECHERCHE\n"
            "- Travaux disponibles sur HAL : https://hal.science/hal-05757737/."
        )

        source = candidatures_app.make_cv_latex(profile, application, draft)

        self.assertIn(
            r"\href{\detokenize{https://hal.science/hal-05757737/}}"
            r"{Article sur HAL}",
            source,
        )
        self.assertNotIn(r"\url{https://hal.science/hal-05757737/}", source)

    def test_cv_normalizes_control_character_bullets_from_pdf_extraction(self):
        draft = (
            "EXPERIENCES PROFESSIONNELLES\n"
            "DATA ANALYST 2025 - 2026\nACME\n"
            "\x7f Mission extraite depuis un PDF.\n"
            "Compétences : Python, SQL\n"
        )
        source = candidatures_app.make_cv_latex(
            {"full_name": "Nom", "email": "", "phone": "", "location": ""},
            {"position": "Data Analyst", "company": "Exemple"},
            draft,
        )

        self.assertNotIn("\x7f", source)
        self.assertIn(r"\item Mission extraite depuis un PDF.", source)

    def test_fallback_pdf_preserves_cv_structure_and_section_rules(self):
        profile = {
            "full_name": "Nom",
            "email": "nom@example.com",
            "phone": "",
            "location": "Angers",
        }
        content = (
            "PROFIL\nStatisticien.\n"
            "EXPERIENCES PROFESSIONNELLES\n"
            "DATA ANALYST 2025 - 2026\nACME\n"
            "- Analyse de données.\n"
            "Compétences : Python, SQL\n"
        )
        self.assertEqual(candidatures_app.pdf_styles(cv=True)["body"].fontSize, 12)

        output = candidatures_app.make_pdf(
            profile,
            {"position": "Data Analyst", "company": "Exemple"},
            content,
            "cv",
        )
        page = PdfReader(output).pages[0]
        text = page.extract_text() or ""

        self.assertEqual(page.mediabox.width, 595.2756)
        self.assertIn("EXPÉRIENCES PROFESSIONNELLES", text)
        self.assertIn("DATA ANALYST", text)
        self.assertIn("2025 - 2026", text)
        self.assertIn("Compétences : Python, SQL", text)

    def test_cv_fallback_pdf_uses_selected_font_size(self):
        profile = {"full_name": "Nom", "email": "", "phone": "", "location": ""}
        with patch("app.pdf_styles", wraps=candidatures_app.pdf_styles) as styles:
            candidatures_app.make_pdf(
                profile, {"position": "Statisticien", "company": "Exemple"},
                "PROFIL\nStatisticien.", "cv", {"font": 13},
            )
        styles.assert_called_once_with(cv=True, font=13)

    def test_cv_layout_renders_selected_projects(self):
        profile = {
            "full_name": "Nom",
            "email": "",
            "phone": "",
            "location": "",
        }
        application = {"position": "Data Scientist", "company": "Exemple"}
        projects = "\n".join(
            f"PROJET {index}\nProjet personnel\n- Résultat {index}\n- Détail {index}"
            for index in range(1, 4)
        )

        source = candidatures_app.make_cv_latex(
            profile,
            application,
            f"PROJETS\n{projects}",
        )

        self.assertIn(r"\cventry{PROJET 1}", source)
        self.assertIn(r"\cventry{PROJET 2}", source)
        self.assertIn(r"\cventry{PROJET 3}", source)
        self.assertNotIn(r"\item Détail 1", source)

    def test_existing_cv_project_descriptions_are_compacted_for_all_exports(self):
        profile = {"full_name": "Nom", "email": "", "phone": "", "location": ""}
        application = {"position": "Biostatisticien", "company": "Exemple"}
        draft = (
            "PROJETS\nChallenge QRT - analyse de survie\n"
            "- Analysé la survie dans un challenge.\n- Compétences : Python, survie\n"
            "Glycémie simulée\n- Projet en cours : évaluation à développer.\n"
            "- Compétences : R, biostatistique\n- À consulter : https://github.com/example/project\n"
        )
        compacted = candidatures_app.compact_cv_project_sections(draft)
        self.assertNotIn("Analysé la survie", compacted)
        self.assertIn("Glycémie simulée (en cours)", compacted)
        self.assertIn("Compétences : R, biostatistique", compacted)
        self.assertIn("https://github.com/example/project", compacted)
        source = candidatures_app.make_cv_latex(profile, application, draft)
        self.assertNotIn("Analysé la survie", source)
        document = Document(candidatures_app.make_cv_docx(profile, application, draft))
        self.assertNotIn("Analysé la survie", "\n".join(p.text for p in document.paragraphs))
        pdf = PdfReader(candidatures_app.make_pdf(profile, application, draft, "cv"))
        self.assertNotIn("Analysé la survie", "\n".join(page.extract_text() for page in pdf.pages))

    def test_cv_experiences_are_sorted_newest_to_oldest_across_formats(self):
        profile = {
            "full_name": "Nom Exemple",
            "email": "",
            "phone": "",
            "location": "",
        }
        application = {"position": "Data Analyst", "company": "Exemple"}
        draft = (
            "PROFIL\nAnalyste de données.\n"
            "EXPERIENCES PROFESSIONNELLES\n"
            "Data Scientist 03/2025 – 09/2025\nPOKAPOK\n"
            "- Mission POKAPOK.\n"
            "Data Analyst, Génétique Statistique\nUniversité d'Angers\n10/2025 – 02/2026\n"
            "- Mission Université.\n"
            "Data Analyst & BI Specialist 04/2026 – 09/2026\nParker Aerospace\n"
            "- Mission Parker.\n"
            "FORMATION\nMaster Data\n"
        )

        sorted_draft = candidatures_app.sort_cv_experience_sections(draft)
        self.assertLess(
            sorted_draft.index("Parker Aerospace"),
            sorted_draft.index("Université d'Angers"),
        )
        self.assertLess(
            sorted_draft.index("Université d'Angers"),
            sorted_draft.index("POKAPOK"),
        )

        source = candidatures_app.make_cv_latex(profile, application, draft)
        self.assertLess(
            source.index(r"\cventry{Data Analyst \& BI Specialist}"),
            source.index(r"\cventry{Data Analyst, Génétique Statistique}"),
        )
        self.assertLess(
            source.index(r"\cventry{Data Analyst, Génétique Statistique}"),
            source.index(r"\cventry{Data Scientist}"),
        )

        docx = Document(io.BytesIO(
            candidatures_app.make_cv_docx(profile, application, draft).getvalue()
        ))
        docx_text = "\n".join(paragraph.text for paragraph in docx.paragraphs)
        self.assertLess(docx_text.index("Parker Aerospace"), docx_text.index("Université d'Angers"))
        self.assertLess(docx_text.index("Université d'Angers"), docx_text.index("POKAPOK"))

        pdf = PdfReader(io.BytesIO(
            candidatures_app.make_pdf(profile, application, draft, "cv").getvalue()
        ))
        pdf_text = "\n".join(page.extract_text() or "" for page in pdf.pages)
        self.assertLess(pdf_text.index("Parker Aerospace"), pdf_text.index("Université d'Angers"))
        self.assertLess(pdf_text.index("Université d'Angers"), pdf_text.index("POKAPOK"))

    def test_cv_experiences_with_named_months_are_sorted_and_dates_rendered(self):
        draft = (
            "PROFILE\nData analyst.\n"
            "PROFESSIONAL EXPERIENCE\n"
            "STATISTICIAN | BUDGET MONITORING Jan 2021 – Dec 2022\n"
            "Centre d'Enseignement Général\n- Managed budget monitoring.\n"
            "DATA ANALYST, GENETICS STATISTICS Oct 2025 – Feb 2026\n"
            "Université d'Angers\n- Analyzed genetic data.\n"
            "DATA ANALYST & BI SPECIALIST Apr 2026 – Sep 2026\n"
            "Parker Aerospace\n- Designed dashboards.\n"
            "EDUCATION\nMaster Data Sciences\n"
        )
        sorted_draft = candidatures_app.sort_cv_experience_sections(draft)
        self.assertLess(sorted_draft.index("Parker Aerospace"), sorted_draft.index("Université d'Angers"))
        self.assertLess(sorted_draft.index("Université d'Angers"), sorted_draft.index("Centre d'Enseignement Général"))

        latex = candidatures_app.make_cv_latex(
            {"full_name": "Nom", "email": "", "phone": "", "location": ""},
            {"position": "Data Analyst", "company": "Exemple"},
            draft,
        )
        self.assertLess(latex.index(r"\cventry{DATA ANALYST \& BI SPECIALIST}"), latex.index(r"\cventry{DATA ANALYST, GENETICS STATISTICS}"))
        self.assertIn("Apr 2026 - Sep 2026", latex)
        self.assertIn("Oct 2025 - Feb 2026", latex)
        self.assertEqual(
            candidatures_app.date_part_start_month("Oct 2025"),
            2025 * 12 + 10,
        )
        self.assertEqual(
            candidatures_app.date_part_start_month("Janvier 2021"),
            2021 * 12 + 1,
        )

    def test_cv_experiences_with_abbreviated_french_months_are_sorted(self):
        draft = (
            "EXPERIENCES PROFESSIONNELLES\n"
            "Data Scientist mars 2025 - sept. 2025\nPOKAPOK\n- Mission.\n\n"
            "Statisticien fév. 2021 - août 2022\nKara Ville\n- Mission.\n\n"
            "Data Analyst oct. 2025 - mars 2026\n\nUniversité d'Angers\n- Mission.\n\n"
            "Data Analyst & BI Specialist avr. 2026 - sept. 2026\nParker Aerospace\n- Mission.\n"
        )
        sorted_draft = candidatures_app.sort_cv_experience_sections(draft)
        self.assertLess(sorted_draft.index("Parker"), sorted_draft.index("Université"))
        self.assertLess(sorted_draft.index("Université"), sorted_draft.index("POKAPOK"))
        self.assertLess(sorted_draft.index("POKAPOK"), sorted_draft.index("Kara"))
        self.assertEqual(candidatures_app.date_part_start_month("fév. 2021"), 2021 * 12 + 2)
        source = candidatures_app.make_cv_latex(
            {"full_name": "Nom", "email": "", "phone": "", "location": ""},
            {"position": "Biostatisticien", "company": "Exemple"}, draft,
        )
        self.assertIn(r"\cventry{Data Analyst \& BI Specialist}{Parker Aerospace}{avr. 2026 - sept. 2026}", source)
        self.assertIn(r"\cventry{Data Analyst}{Université d'Angers}{oct. 2025 - mars 2026}", source)

    def test_cv_latex_splits_semicolon_education(self):
        profile = {
            "full_name": "Moubarak LASSISSI",
            "location": "Angers",
            "email": "moubarak@example.com",
            "phone": "+33000000000",
            "certifications": (
                "AWS Certified Machine Learning - Specialty\nDocker and Kubernetes\n"
                "Foundations of Deep Reinforcement Learning with PyTorch\n"
                "Generative AI and LLMs: Architecture and Data Preparation\nWorking with SSH\n"
                "Databases and SQL for Data Science with Python\nPython with Jupyter Notebooks\n"
                "Power BI Bootcamp - Learn by Building a Real-World Project\n"
                "Azure DevOps and Continuous Delivery with Git\nAzure Devops Boards Projects\n"
                "Alteryx Mastery: Data Analytics & Workflow Automation\n"
                "Data Modeling with Power BI: Advanced DAX Calculations\n"
                "Creative Designing in Power BI\n"
                "Identifiant du diplôme : Creative Designing in Power BI\n"
                "Python for Data Science, AI & Development\n"
                "Developing AI Applications with Python and Flask"
            ),
            "languages": "Français : Langue maternelle\nAnglais : Professionnel",
        }
        application = {"position": "Data Scientist", "company": "Baker Tilly"}
        draft = """PROFIL
Data Scientist spécialisé en modélisation statistique et analyse de données. Expert R et SQL, maîtrise du traitement de données volumétriques et exploitation de sources administratives.
COMPETENCES CLES
- Conception et déploiement de modèles Machine Learning
- Analyse statistique avancée
- Préparation et structuration de données
- Conception de tableaux de bord interactifs
- Développement avec R, Python, SQL et Power BI
- Industrialisation avec Git, MLflow et Docker
EXPERIENCES PROFESSIONNELLES
DATA ANALYST & BI SPECIALIST 04/2026 – 09/2026
Parker Aerospace
- Produire et assurer la fiabilité des indicateurs de gestion et du reporting.
- Coordonner avec les équipes métier pour définir les besoins.
- Concevoir des tableaux de bord interactifs avec Power BI.
DATA ANALYST, GÉNÉTIQUE STATISTIQUE 10/2025 – 02/2026
Université d'Angers
- Analyser des données génétiques volumineuses.
- Réaliser des tests statistiques avancés.
- Développer du code statistique avec R.
DATA SCIENTIST 03/2025 – 09/2025
POKAPOK & IMT Atlantique
- Réaliser des analyses statistiques et modélisations prédictives.
- Industrialiser les analyses avec Git, MLflow et Docker.
- Analyser les erreurs de prédiction des modèles.
STATISTICIEN | SUIVI BUDGÉTAIRE 01/2021 – 12/2022
Centre d'Enseignement Général
- Gérer le suivi budgétaire et l'analyse des dépenses.
- Construire des indicateurs et tableaux de bord.
FORMATION
MASTER EN DATA SCIENCES 2025 – 2026 ; MASTER EN INGÉNIERIE STATISTIQUE ; Nantes Universités ; 2023 – 2025 ; LICENCE EN MATHÉMATIQUES ; Université de Brest ; 2022 – 2023 ; LICENCE MATHÉMATIQUES STATISTIQUES ; Université de Kara ; 2017 – 2020 ; APTITUDES
- Communication claire
- Flexibilité et adaptation
- Esprit d'équipe
LOGICIELS
- R
- Python
- SQL
- Power BI
- Git
- Spark
- Azure
"""
        source = candidatures_app.make_cv_latex(profile, application, draft)
        self.assertIn(r"\cveducation{MASTER EN INGÉNIERIE STATISTIQUE}{Nantes Université}{2023 - 2025}", source)
        self.assertIn(r"\cveducation{MASTER EN DATA SCIENCES}{}{2025 - 2026}", source)
        self.assertIn(
            r"\cveducation{LICENCE EN MATHÉMATIQUES}{Université de Brest}{2022 - 2023}",
            source,
        )
        self.assertIn(
            r"\cveducation{LICENCE MATHÉMATIQUES STATISTIQUES}{Université de Kara}{2017 - 2020}",
            source,
        )
        self.assertNotIn(r"\cvsection{Aptitudes}", source)
        self.assertNotIn(r"\cvsection{Compétences clés}", source)
        self.assertLess(source.index(r"\cvsection{Profil}"), source.index(r"\cvsection{Expériences professionnelles}"))
        self.assertIn("AWS Certified Machine Learning", source)
        self.assertIn("Docker and Kubernetes", source)
        self.assertNotIn("Developing AI Applications with Python and Flask", source)
        self.assertNotIn("Identifiant du diplôme", source)
        if candidatures_app.shutil.which("xelatex"):
            try:
                output = candidatures_app.compile_latex(source)
            except RuntimeError as error:
                self.assertIn("police lisible", str(error))
            else:
                pdf = PdfReader(output)
                text = "\n".join(page.extract_text() or "" for page in pdf.pages)
                self.assertIn("Nantes Université", text)
                self.assertIn("Université de Kara", text)
                self.assertNotIn("Communication claire", text)

    def test_cv_includes_only_certifications_relevant_to_job(self):
        profile = {
            "full_name": "Nom", "email": "", "phone": "", "location": "",
            "certifications": (
                "AWS Certified Machine Learning - Specialty\nDocker and Kubernetes\n"
                "Foundations of Deep Reinforcement Learning with PyTorch\n"
                "Generative AI and LLMs: Architecture and Data Preparation\n"
                "Working with SSH\nDatabases and SQL for Data Science with Python\n"
                "Power BI Bootcamp - Learn by Building a Real-World Project\n"
                "Alteryx Mastery: Data Analytics & Workflow Automation"
            ),
        }
        application = {
            "position": "Data Analyst",
            "job_description": "Créer des tableaux de bord Power BI et préparer les données avec SQL.",
        }
        source = candidatures_app.make_cv_latex(
            profile, application, "PROFIL\nAnalyste de données.\n"
        )
        self.assertIn("Power BI Bootcamp", source)
        self.assertIn("Databases and SQL for Data Science", source)
        self.assertNotIn("AWS Certified", source)
        self.assertNotIn("Working with SSH", source)
        self.assertEqual(
            candidatures_app.select_relevant_items(
                candidatures_app.profile_list(profile, "certifications"), application
            ),
            [
                "Power BI Bootcamp - Learn by Building a Real-World Project",
                "Databases and SQL for Data Science with Python",
            ],
        )

    def test_cv_project_public_link_is_clickable_in_exports(self):
        profile = {
            "full_name": "Nom Exemple",
            "email": "",
            "phone": "",
            "location": "",
        }
        application = {"position": "Data Analyst", "company": "Exemple"}
        url = "https://github.com/exemple/solarwatch"
        content = (
            "PROJETS\nSolarWatch\nProjet personnel\n"
            "- Résultat documenté : alertes candidates.\n"
            f"- À consulter : {url}"
        )

        latex = candidatures_app.make_cv_latex(profile, application, content)
        self.assertIn(rf"\href{{\detokenize{{{url}}}}}", latex)
        if candidatures_app.shutil.which("xelatex"):
            pdf_output = candidatures_app.compile_latex(latex, one_page=True)
            pdf = PdfReader(pdf_output)
            self.assertEqual(len(pdf.pages), 1)
            self.assertTrue(any(
                annotation.get_object().get("/A", {}).get("/URI") == url
                for annotation in pdf.pages[0].get("/Annots", [])
            ))

        docx_output = candidatures_app.make_cv_docx(profile, application, content)
        with zipfile.ZipFile(docx_output) as archive:
            relationships = archive.read("word/_rels/document.xml.rels").decode()
        self.assertIn(url, relationships)
        self.assertIn("TargetMode=\"External\"", relationships)

        pdf = PdfReader(io.BytesIO(candidatures_app.make_pdf(profile, application, content, "cv").getvalue()))
        annotations = pdf.pages[0].get("/Annots", [])
        self.assertTrue(any(
            annotation.get_object().get("/A", {}).get("/URI") == url
            for annotation in annotations
        ))

    def test_cv_prioritizes_tools_matching_the_job(self):
        profile = {
            "full_name": "Nom", "email": "", "phone": "", "location": "",
        }
        application = {
            "position": "Data Analyst",
            "job_description": "Créer des tableaux de bord Power BI avec DAX et SQL.",
        }
        draft = (
            "PROFIL\nAnalyste de données.\nLOGICIELS\n"
            "Power BI · SQL · Python · R · Excel · Power Query · DAX · Git · Docker · Azure DevOps"
        )
        source = candidatures_app.make_cv_latex(profile, application, draft)
        self.assertIn("Power BI", source)
        self.assertIn("SQL", source)
        self.assertIn("DAX", source)
        self.assertNotIn("Docker", source)

    def test_cv_tools_include_all_tools_documented_in_experience_skills(self):
        application = {
            "position": "Data Analyst",
            "job_description": "Power BI, DAX et SQL.",
        }
        draft = (
            "PROFIL\nAnalyste de données.\n"
            "EXPERIENCES PROFESSIONNELLES\nDATA ANALYST 2024 - 2025\nACME\n"
            "- Création de tableaux de bord.\n"
            "Compétences : Python, SQL, Power BI, DAX, Docker\n"
        )

        tailored = candidatures_app.synchronize_cv_tools(draft, application["job_description"])
        tools_section = tailored.split("LOGICIELS", 1)[1]

        self.assertIn("Python", tools_section)
        self.assertIn("SQL", tools_section)
        self.assertIn("Power BI", tools_section)
        self.assertIn("DAX", tools_section)
        self.assertIn("Docker", tools_section)
        self.assertLess(tools_section.index("SQL"), tools_section.index("Docker"))

    def test_cv_tools_exclude_methods_models_and_specialist_concepts(self):
        draft = (
            "PROFIL\nStatisticien.\n"
            "EXPERIENCES PROFESSIONNELLES\nSTATISTICIEN 2024 - 2025\nACME\n"
            "- Modélisation de réseaux.\n"
            "Compétences : tableaux de bord, modélisation statistique, R, Python, SQL, "
            "DB2, PyTorch, scikit-learn, Dash, Docker, Azure DevOps, Azure, Power BI, "
            "DAX, Power Automate, ANOVA, tests du rapport de vraisemblance, QTL, "
            "ARACNE, MLP, RNN\n"
        )

        tailored = candidatures_app.synchronize_cv_tools(draft, "Python, SQL, Power BI")
        tools_section = tailored.split("LOGICIELS", 1)[1]

        for tool in (
            "R", "Python", "SQL", "DB2", "PyTorch", "scikit-learn", "Dash",
            "Docker", "Azure DevOps", "Azure", "Power BI", "DAX", "Power Automate",
        ):
            self.assertIn(tool, tools_section)
        for concept in (
            "tableaux de bord", "modélisation statistique", "ANOVA",
            "tests du rapport de vraisemblance", "QTL", "ARACNE", "MLP", "RNN",
        ):
            self.assertNotIn(concept, tools_section)

    def test_cv_technical_skills_merge_tools_and_prioritize_the_offer(self):
        content = (
            "PROFIL\nStatisticien.\n"
            "EXPERIENCES PROFESSIONNELLES\nSTATISTICIEN 2024 - 2025\nACME\n"
            "- Analyse statistique.\n"
            "Compétences : R, Python, modélisation statistique, ANOVA, QTL\n"
            "COMPETENCES TECHNIQUES\nStatistiques et ML : R\n"
        )

        synchronized = candidatures_app.synchronize_cv_sections(
            content, "Modélisation statistique et ANOVA"
        )
        technical = synchronized.split("COMPETENCES TECHNIQUES", 1)[1].split("EXPERIENCES", 1)[0]

        self.assertIn("Modélisation statistique", technical)
        self.assertIn("ANOVA", technical)
        self.assertIn("QTL", technical)
        self.assertIn("R", technical)
        self.assertIn("Python", technical)
        self.assertNotIn("LOGICIELS", synchronized)
        self.assertLess(synchronized.index("COMPETENCES TECHNIQUES"), synchronized.index("EXPERIENCES"))
        self.assertLess(technical.index("ANOVA"), technical.index("Python"))
        self.assertNotIn("Docker", synchronized)
        self.assertEqual(synchronized, candidatures_app.synchronize_cv_sections(
            synchronized, "Modélisation statistique et ANOVA"
        ))

    def test_cv_exports_show_one_skills_section_before_experience(self):
        profile = {"full_name": "Nom", "email": "", "phone": "", "location": ""}
        application = {"position": "Data Analyst", "company": "Exemple", "job_description": "Power BI, SQL et ANOVA"}
        draft = (
            "PROFIL\nAnalyste de données.\n"
            "EXPERIENCES PROFESSIONNELLES\nAnalyste 2024 - 2025\nExemple\n- Rapports.\n"
            "COMPETENCES TECHNIQUES\nANOVA · SQL\nLOGICIELS\nPower BI · SQL\n"
        )
        latex = candidatures_app.make_cv_latex(profile, application, draft)
        self.assertEqual(latex.count(r"\cvsection{Compétences techniques}"), 1)
        self.assertNotIn(r"\cvsection{Outils}", latex)
        self.assertLess(latex.index(r"\cvsection{Profil}"), latex.index(r"\cvsection{Compétences techniques}"))
        self.assertLess(latex.index(r"\cvsection{Compétences techniques}"), latex.index(r"\cvsection{Expériences professionnelles}"))
        self.assertIn("Power BI", latex)
        self.assertIn("Langages et données :", latex)
        self.assertIn("Statistiques et ML :", latex)
        self.assertIn("Outils et BI :", latex)
        document = Document(candidatures_app.make_cv_docx(profile, application, draft))
        text = "\n".join(paragraph.text for paragraph in document.paragraphs)
        self.assertLess(text.index("COMPETENCES TECHNIQUES"), text.index("EXPERIENCES PROFESSIONNELLES"))
        self.assertNotIn("\nLOGICIELS\n", text)
        pdf = PdfReader(candidatures_app.make_pdf(profile, application, draft, "cv"))
        text = "\n".join(page.extract_text() for page in pdf.pages)
        self.assertLess(text.index("COMPÉTENCES TECHNIQUES"), text.index("EXPÉRIENCES PROFESSIONNELLES"))
        self.assertNotIn("\nOUTILS\n", text)

    def test_generated_skill_sections_remove_undocumented_offer_tools(self):
        generated = (
            "PROFIL\nAnalyste.\nCOMPETENCES TECHNIQUES\nPython · Airflow · SQL\n"
            "LOGICIELS\n- Python\n- Snowflake\n"
        )
        cleaned = candidatures_app.drop_ungrounded_claims(generated, "Expérience en Python et SQL.")
        self.assertIn("Python", cleaned)
        self.assertIn("SQL", cleaned)
        self.assertNotIn("Airflow", cleaned)
        self.assertNotIn("Snowflake", cleaned)

    def test_english_cv_merged_skills_keep_english_heading(self):
        profile = {"full_name": "Name", "email": "", "phone": "", "location": ""}
        application = {"position": "Data Analyst", "company": "Example", "job_description": "Python and SQL"}
        draft = (
            "PROFILE\nData analyst.\nPROFESSIONAL EXPERIENCE\nAnalyst 2024 - 2025\nExample\n- Analysed data.\n"
            "TECHNICAL SKILLS\nPython\nTOOLS\nSQL\nEDUCATION\nMaster in Statistics"
        )
        document = Document(candidatures_app.make_cv_docx(profile, application, draft))
        text = "\n".join(paragraph.text for paragraph in document.paragraphs)
        self.assertIn("TECHNICAL SKILLS", text)
        self.assertNotIn("COMPETENCES TECHNIQUES", text)
        self.assertLess(text.index("PROFILE"), text.index("TECHNICAL SKILLS"))
        self.assertLess(text.index("TECHNICAL SKILLS"), text.index("PROFESSIONAL EXPERIENCE"))

    def test_experience_matching_uses_tools_listed_after_each_experience(self):
        base_cv = (
            "EXPERIENCES PROFESSIONNELLES\n"
            "Analyste commercial 2024 - 2025\nACME\n"
            "- Suivi des indicateurs.\n"
            "Compétences : Power BI, SQL\n"
            "FORMATION\nMaster"
        )
        self.post_form("/applications", data={
            "company": "Exemple",
            "position": "Data Analyst",
            "job_description": "Power BI et SQL",
        })
        with candidatures_app.app.app_context():
            application = candidatures_app.get_db().execute(
                "SELECT * FROM applications"
            ).fetchone()
            choices = candidatures_app.ensure_application_experience_choices(
                application, base_cv
            )

        self.assertIn("Power BI", choices[0]["match_skills"])
        self.assertIn("SQL", choices[0]["match_skills"])
        self.assertIn("Power BI", choices[0]["matching_text"])

    def test_cv_long_content_is_not_shrunk_below_readable_size(self):
        if not candidatures_app.shutil.which("xelatex"):
            self.skipTest("XeLaTeX is not installed")
        profile = {
            "full_name": "Nom Exemple", "email": "nom@example.com",
            "phone": "", "location": "Angers",
        }
        application = {"position": "Data Analyst", "company": "Exemple"}
        content = "PROFIL\n" + "\n".join(
            f"Expérience détaillée numéro {index} avec des missions d'analyse, "
            "de reporting et de traitement de données décrites avec précision."
            for index in range(1, 81)
        )
        with self.assertRaisesRegex(RuntimeError, "police lisible"):
            candidatures_app.compile_latex(
                candidatures_app.make_cv_latex(profile, application, content)
            )

    def test_cv_layout_defaults_use_readable_one_page_settings(self):
        layout = candidatures_app.parse_cv_layout()
        self.assertEqual(layout["font"], 12)
        self.assertEqual(candidatures_app.parse_cv_layout({"font": 9.5})["font"], 12)
        self.assertEqual(candidatures_app.parse_cv_layout({"font": 12})["font"], 12)
        self.assertEqual(candidatures_app.parse_cv_layout({"font": 13})["font"], 13)
        self.assertEqual(candidatures_app.parse_cv_layout({"font": 13.5})["font"], 12)
        self.assertEqual(layout["margin"], 1.2)
        self.assertEqual(layout["spacing"], 1.0)

    def test_cv_fallback_pdf_keeps_long_content_readable_on_multiple_pages(self):
        profile = {
            "full_name": "Nom Exemple", "email": "nom@example.com",
            "phone": "", "location": "Angers",
        }
        application = {"position": "Data Analyst", "company": "Exemple"}
        content = "PROFIL\n" + "\n".join(
            f"Mission détaillée numéro {index} avec analyse, reporting et données."
            for index in range(1, 45)
        )
        pdf = PdfReader(io.BytesIO(
            candidatures_app.make_pdf(profile, application, content, "cv").getvalue()
        ))
        self.assertGreater(len(pdf.pages), 1)
        self.assertIn("Mission détaillée numéro 44", "\n".join(page.extract_text() for page in pdf.pages))


    def test_profile_sections_and_experience_skills_in_latex(self):
        profile = {
            "full_name": "A", "email": "", "phone": "", "location": "",
            "languages": "Français – natif\nAnglais – B2", "hobbies": "Course; Échecs",
            "certifications": "PL-300 – 2025", "achievements": "",
        }
        draft = (
            "PROFIL\nTexte\nEXPERIENCES PROFESSIONNELLES\nDATA ANALYST 04/2026 – 09/2026\nACME\n"
            "- Réduit le reporting de 40 %\nCompétences : SQL, Power BI\n"
            "LANGUES\nChinois\n"
        )
        source = candidatures_app.make_cv_latex(
            profile, {"position": "Data Analyst", "company": "X"}, draft
        )
        self.assertIn(r"\cvskills{SQL, Power BI}", source)
        self.assertIn("Anglais: B2", source)
        self.assertNotIn("Chinois", source)
        self.assertIn(r"\cvsection{Certifications}", source)
        self.assertIn(r"\cvsection{Loisirs}", source)
        self.assertIn("Échecs", source)
        if candidatures_app.shutil.which("xelatex"):
            self.assertEqual(len(PdfReader(candidatures_app.compile_latex(source)).pages), 1)

    def test_cv_language_section_is_translated_from_profile_in_all_export_formats(self):
        profile = {
            "full_name": "Moubarak LASSISSI",
            "email": "candidate@example.com",
            "phone": "+33123456789",
            "location": "Angers",
            "languages": "Français : Langue maternelle\nAnglais : Professionnel",
        }
        application = {"position": "Statistical Assistant", "company": "UNESCO"}
        english_draft = (
            "PROFILE\nStatistical analyst.\n"
            "LANGUAGES\nFrançais : Langue maternelle\nAnglais : Professionnel\n"
        )

        latex = candidatures_app.make_cv_latex(profile, application, english_draft)
        self.assertIn("French: Native", latex)
        self.assertIn("English: Professional", latex)
        self.assertNotIn("Français", latex)
        self.assertNotIn("Langue maternelle", latex)
        self.assertNotIn("Professionnel", latex)

        docx = Document(io.BytesIO(
            candidatures_app.make_cv_docx(profile, application, english_draft).getvalue()
        ))
        docx_text = "\n".join(paragraph.text for paragraph in docx.paragraphs)
        self.assertIn("French: Native", docx_text)
        self.assertIn("English: Professional", docx_text)
        self.assertNotIn("Français", docx_text)
        self.assertNotIn("Langue maternelle", docx_text)

        pdf = PdfReader(io.BytesIO(
            candidatures_app.make_pdf(profile, application, english_draft, "cv").getvalue()
        ))
        pdf_text = "\n".join(page.extract_text() or "" for page in pdf.pages)
        self.assertIn("French: Native", pdf_text)
        self.assertIn("English: Professional", pdf_text)
        self.assertNotIn("Français", pdf_text)

        french = candidatures_app.replace_cv_language_section(
            "PROFIL\nAnalyste.\nLANGUAGES\nFrench: Native\nEnglish: Professional",
            profile,
            "fr",
        )
        self.assertIn("LANGUES\nFrançais: Langue maternelle\nAnglais: Professionnel", french)
        self.assertNotIn("French: Native", french)

    def test_cv_prompts_leave_language_section_to_application(self):
        profile = {
            "full_name": "Nom",
            "email": "",
            "phone": "",
            "location": "",
            "resume_source": "Data analyst, Python.",
        }
        application = {
            "position": "Data Analyst",
            "company": "Exemple",
            "location": "",
            "job_description": "Data analysis.",
        }
        english_prompt = candidatures_app.build_prompt(
            "cv", profile, application, language="en"
        )
        french_prompt = candidatures_app.build_prompt(
            "cv", profile, application, language="fr"
        )
        self.assertIn("Do NOT write a LANGUAGES section", english_prompt)
        self.assertIn("Ne génère pas de rubrique LANGUES", french_prompt)
        self.assertIn(
            "Write every completed experience and project bullet with a conjugated past-tense action verb",
            english_prompt,
        )
        self.assertIn("Candidate-confirmed facts and corrections in the current profile take precedence", english_prompt)
        self.assertIn("Le CV principal et les corrections confirmées par le candidat priment", french_prompt)
        self.assertIn("ne prétends pas établir une causalité", french_prompt)
        self.assertEqual(
            candidatures_app.cv_location({"location": "Angers"}, "en", {"location": "Montréal, QC"}),
            "Angers",
        )
        self.assertEqual(
            candidatures_app.cv_location({"location": "Angers"}, "fr", {"location": "Brest"}),
            "Angers | Mobilité nationale",
        )

    def test_generated_english_cv_uses_profile_languages_and_empty_response_stays_empty(self):
        self.post_form("/profile", data={
            "resume_source": "Data analyst, SQL.",
            "languages": "Français : Langue maternelle\nAnglais : Professionnel",
        })
        self.post_form("/applications", data={
            "company": "Exemple",
            "position": "Statistical Assistant",
            "job_description": "Prepare statistical reports.",
        })
        with candidatures_app.app.app_context():
            application_id = candidatures_app.get_db().execute(
                "SELECT id FROM applications"
            ).fetchone()["id"]

        with patch(
            "app.generate_with_free_api",
            return_value=(
                "PROFILE\nStatistical analyst.\nLANGUAGES\n"
                "Français : Langue maternelle\nAnglais : Professionnel"
            ),
        ):
            self.post_form(
                f"/applications/{application_id}/draft",
                data={
                    "kind": "cv",
                    "provider": "api",
                    "allow_cloud": "yes",
                    "language": "en",
                },
            )
        with candidatures_app.app.app_context():
            application = candidatures_app.get_application(application_id)
            self.assertIn(
                "LANGUAGES\nFrench: Native\nEnglish: Professional",
                application["cv_draft"],
            )
            self.assertNotIn("Français", application["cv_draft"])

        self.post_form("/applications", data={
            "company": "Autre",
            "position": "Data Analyst",
            "job_description": "Analyze datasets.",
        })
        with candidatures_app.app.app_context():
            empty_application_id = candidatures_app.get_db().execute(
                "SELECT id FROM applications WHERE company = 'Autre'"
            ).fetchone()["id"]
        with patch("app.generate_with_free_api", return_value=""):
            self.post_form(
                f"/applications/{empty_application_id}/draft",
                data={
                    "kind": "cv",
                    "provider": "api",
                    "allow_cloud": "yes",
                    "language": "en",
                },
            )
        with candidatures_app.app.app_context():
            application = candidatures_app.get_application(empty_application_id)
            self.assertEqual(application["cv_draft"], "")

    def test_cv_layout_is_validated_and_applied(self):
        self.assertEqual(candidatures_app.parse_cv_layout('{"font": 99, "accent": "zzz"}')["font"], 12)
        profile = {"full_name": "A", "email": "", "phone": "", "location": ""}
        application = {"position": "Data", "company": "X"}
        source = candidatures_app.make_cv_latex(
            profile, application, "PROFIL\nTexte\n", {"font": 9.5, "margin": 2, "accent": "1F3A5F"}
        )
        self.assertIn("left=2.0cm,right=2.0cm,top=0.9cm,bottom=0.9cm", source)
        self.assertIn("{HTML}{1F3A5F}", source)
        self.assertNotIn("@@", source)


if __name__ == "__main__":
    unittest.main()
