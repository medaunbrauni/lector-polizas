"""Pruebas de regresión (unittest, sin dependencias nuevas): python -m unittest discover tests"""
import os
import tempfile
import unittest
from types import SimpleNamespace

_dir = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_dir}/t.db"
os.environ["STORAGE_PATH"] = _dir

from fastapi import Depends, FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from api.database import SessionLocal, init_db  # noqa: E402
from api.extractores_especializados import hdi  # noqa: E402
from api.extractores_especializados.ana import extraer_agente, extraer_datos_vehiculo, extraer_vigencia, extraer_finanzas, extraer_moneda, extraer_forma_pago  # noqa: E402
from api.models.db_models import (  # noqa: E402
    Compania, Ramo, Subramo, ReglaExtraccion, CampoExtraido, CampoDefinido, Extraccion, PolizaEntrenamiento, UsoIA,
)
from api.routers import entrenamiento, metricas  # noqa: E402
from api.services.ai_utils import ClienteMedido, parse_claude_json  # noqa: E402
from api.services.batch_trainer import cobertura_lote, probar_regex_en_lote  # noqa: E402


_HDI = "\n".join([
    "PÓLIZA DE SEGURO",
    "Ramo: VEHÍCULOS RESIDENTES HDI Autos y Pick Ups",
    "HDI SEGUROS, S.A. DE C.V., que en lo sucesivo se llamará “La Compañia”, asegura de",
    "conformidad con las cláusulas de esta póliza",
    "responsabilidad máxima.",
    "LOURDES ALEJANDRA DEL HOYO GUERRA",
    "RFC: HOGL810714AB1",
    "CALLE 1 Tel: 4494830110 CELAYA, GUANAJUATO",
    "Vigencia: Desde las 12:00 hrs. del 29/11/2026 Hasta las 12:00 hrs. del 29/11/2027",
    "Póliza: 13-182296-1",
    "Póliza Anterior :13-100",
])


class Puros(unittest.TestCase):
    def test_hdi_fase1(self):
        self.assertEqual(hdi.extraer(_HDI), {
            "documento": "13-182296-1", "rfc": "HOGL810714AB1", "nombre_cliente": "LOURDES ALEJANDRA DEL HOYO GUERRA",
            "desde": "29/NOV/2026", "hasta": "29/NOV/2027",
            "direccion_completa": "CALLE 1 Tel: 4494830110 CELAYA, GUANAJUATO",
        })
        self.assertEqual(hdi.detectar_subramo_por_titulo_hdi(_HDI), "Automóviles")
        self.assertEqual(hdi.detectar_subramo_por_titulo_hdi("Ramo: VEHÍCULOS RESIDENTES CAMIONES"), "Camiones")
        self.assertEqual(hdi.extraer("texto ajeno"), {})

    def test_hdi_vehiculo_fase2(self):
        t = "\n".join([
            "NISSAN, MARCH 2014 Clave: HATNI017028-2014 Puertas: 5",
            "versión: ADVANCE, L4, 1.6L, 106 CP, 5 PUERTAS, STD Transmisión: MANUAL Placas: GLB919D",
            "Serie: 3N1CK3CD6EL242392 Cilindros: 4 Servicio: PARTICULAR Ocupantes: 5",
            "No Motor: Uso: AUTOMÓVILES RESIDENTES Aire Acondicionado: Si",
        ])
        v = hdi.extraer_datos_vehiculo(t)
        self.assertEqual(v["descripcion_veh"], "NISSAN, MARCH 2014 Clave: HATNI017028-2014 versión: ADVANCE, L4, 1.6L, 106 CP, 5 PUERTAS, STD")
        self.assertEqual((v["modelo"], v["tipo_vehiculo"], v["motor"], v["placas"]), ("2014", "AUTOMÓVILES RESIDENTES", None, "GLB919D"))
        v = hdi.extraer_datos_vehiculo("Serie: ABC Servicio: P" + chr(10) + "Núm. de Motor: SN Uso: CARGA Placas: S/N")
        self.assertEqual((v["motor"], v["placas"]), ("SN", "S/N"))
        self.assertEqual(hdi.normalizar_placa("TLR3149"), "TLR-3149")

    def test_hdi_pago_fase3(self):
        t = "\n".join([
            "ANUAL EFECTIVO",
            "Prima Neta Descuento P M ri ó m d a u l d o e s R F e r c a a c r c g i o o n P a a d g o o R A e u d to u r c iz c a ió d n a d D e e r P e ó c l h iz o a I.V.A. Total a pagar",
            "6,728.33 -2,207.93 0.00 0.00 0.00 725.00 839.27 6,084.68",
        ])
        self.assertEqual(hdi.extraer_pago(t), {
            "prima_neta": "6728.33", "descuento": "2207.93", "recargos": "0.00", "derechos": "725.00",
            "iva": "839.27", "prima_total": "6084.68", "sub_total": "5245.41",
            "forma_pago": "Anual Efectivo", "moneda": "Pesos",
        })
        self.assertEqual(hdi.extraer_pago("sin tabla"), {})

    def test_hdi_ramo_subramo_y_agente(self):
        self.assertEqual(hdi.detectar_ramo_subramo_hdi("PÓLIZA DE SEGURO\nRamo: CAMIONES\nx"), ("Vehículos", "Camiones"))
        danos = "PÓLIZA DE SEGURO DE DAÑOS\nOperación: Daños\nTipo de Póliza: RESPONSABILIDAD CIVIL PROFESIONAL AGENTES\n" + "x" * 600 + "\nRamo: DAÑOS"
        self.assertEqual(hdi.detectar_ramo_subramo_hdi(danos), ("Daños", "Responsabilidad Civil Profesional"))
        self.assertEqual(hdi.detectar_ramo_subramo_hdi("Operación: Daños\nTipo de Póliza: SEGURO PAQUETE EMPRESARIAL RIESGOS NOMBRADOS"), ("Daños", "Empresariales"))
        self.assertEqual(hdi.detectar_ramo_subramo_hdi("Operación: Daños\nTipo de Póliza: OTRO"), ("Daños", None))
        self.assertEqual(hdi.detectar_ramo_subramo_hdi("texto ajeno"), (None, None))
        t = "Agente: 058444 JIRO Y ASOCIADOS AGENTE DE SEGUROS Y FIANZAS SA DE CV Tarifa: 1\nAgente: 054900 JIRO Y ASOCIADOS AGENTE DE"
        self.assertEqual(hdi.extraer_agente(t), {"agente_clave": "058444", "agente_nombre": "JIRO Y ASOCIADOS AGENTE DE SEGUROS Y FIANZAS SA DE CV"})

    def test_hdi_direccion_cp_colonia_municipio(self):
        d = "TINTORETTO No. Ext. 106 A RENACIMIENTO, C.P 38060 Tel: 7775114878 CELAYA, GUANAJUATO"
        self.assertEqual(hdi.extraer_colonia_municipio_cp(d), {"cp": "38060", "colonia": "RENACIMIENTO", "municipio": "CELAYA"})
        # colonia fuera del catálogo: se conserva la del PDF; municipio sale del catálogo
        d = "ADOLFO LOPEZ MATEOS ORIENTE No. Ext. 1286 No. Int: LOCAL 6 D PABELLÓN DEL CAMPESTRE, C.P 38080 Tel: 4611471456 CELAYA, GUANAJUATO"
        self.assertEqual(hdi.extraer_colonia_municipio_cp(d)["colonia"], "PABELLÓN DEL CAMPESTRE")
        # sin colonia ni municipio en el PDF: se toman de Correos
        r = hdi.extraer_colonia_municipio_cp("CALLE 1, C.P 38060")
        self.assertEqual((r["municipio"], r["colonia"]), ("Celaya", "Claustros de Arboledas"))
        self.assertEqual(hdi.extraer_colonia_municipio_cp("sin cp"), {})
        self.assertIn("direccion_completa", hdi.extraer(_HDI))

    def test_vigencia_ana(self):
        r = extraer_vigencia("x\nD10 M03 A2026 D10 M03 A2026 D10 M03 A2027\ny")
        self.assertEqual(r, {"desde": "10/MAR/2026", "hasta": "10/MAR/2027"})
        self.assertEqual(extraer_vigencia("sin fechas"), {})

    def test_vehiculo_ana_con_vacios_y_sn(self):
        t = ("Tipo:AUTOS Descripción: FORD ESCAPE TITANIUM .\n"
             "Carga:NO PELIG. No.Motor: Capacidad:05 PASAJEROS Modelo: 2020\n"
             "Clave: M1 Color: Serie: 1FMCU0J92LUA88671 Placas:\n")
        self.assertEqual(extraer_datos_vehiculo(t), {
            "descripcion_veh": "FORD ESCAPE TITANIUM", "motor": None, "serie": "1FMCU0J92LUA88671", "modelo": "2020", "placas": None})
        v = extraer_datos_vehiculo("No.Motor:SN Capacidad:05 Placas: S/N")
        self.assertEqual((v["motor"], v["placas"]), ("SN", "S/N"))

    def test_finanzas_ana(self):
        t = ("Solicitud: NUEVA Cobertura: AMPLIA Pagos Subsecuentes Recargos: $1,489.53\n"
             "Uso: PARTICULAR Moneda: NACIONAL Inicial: $0.00Gastos: $750.00\n"
             "Servicio:PARTICULAR Forma de pago:Contado Subsecuente $0.00I.V.A.: $1,736.61\n"
             "Bonificación : $0.00 Prima Neta: $10,103.82Prima Total: $12,590.43\n")
        self.assertEqual(extraer_finanzas(t), {
            "prima_neta": "10103.82", "recargos": "1489.53", "derechos": "750.00", "iva": "1736.61",
            "prima_total": "12590.43", "sub_total": "10853.82"})
        self.assertEqual((extraer_moneda(t), extraer_forma_pago(t)), ("Nacional", "Contado"))
        self.assertIsNone(extraer_moneda("Moneda: Inicial: $0.00"))
        self.assertIsNone(extraer_finanzas("sin montos")["sub_total"])

    def test_agente_ana_clave_y_nombre_pegados(self):
        t = "x\nCanal de Venta, Agente: 17719JIRO Y ASOCIADOS AGENTE DE SEGUROS Tel.5555669566\n"
        self.assertEqual(extraer_agente(t), {"agente_clave": "17719", "agente_nombre": "JIRO Y ASOCIADOS AGENTE DE SEGUROS"})
        self.assertEqual(extraer_agente("Agente: Tel.55"), {})

    def test_ana_exige_campos_basicos(self):
        from api.extractores_especializados.registry import SIN_COMPLETITUD
        self.assertNotIn("ANA Seguros", SIN_COMPLETITUD)
        self.assertNotIn("HDI Seguros", SIN_COMPLETITUD)

    def test_regex_exige_el_valor_correcto(self):
        ps = [SimpleNamespace(id=1, nombre_archivo="a", texto_pdf="Poliza: 123"),
              SimpleNamespace(id=2, nombre_archivo="b", texto_pdf="Poliza: 999")]
        m = probar_regex_en_lote(r"Poliza:\s*(\d+)", ps, {1: "123", 2: "000"})
        self.assertEqual([x["coincide"] for x in m], [True, False])
        self.assertEqual(cobertura_lote(m), 1)

    def test_parse_json_con_fences(self):
        self.assertEqual(parse_claude_json('```json\n{"a": 1}\n```'), {"a": 1})


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()
        app = FastAPI()
        app.include_router(entrenamiento.router)
        app.include_router(metricas.router)
        cls.c = TestClient(app)
        with SessionLocal() as db:
            co = Compania(nombre="Test"); db.add(co); db.flush()
            ra = Ramo(nombre="Autos", compania_id=co.id); db.add(ra); db.flush()
            sub = Subramo(nombre="Individual", ramo_id=ra.id); db.add(sub); db.flush()
            cls.sub = sub.id
            r1 = ReglaExtraccion(subramo_id=sub.id, nombre_campo="rfc", patron_regex="a", activo=False)
            r2 = ReglaExtraccion(subramo_id=sub.id, nombre_campo="rfc", patron_regex="b", activo=True)
            db.add_all([r1, r2]); db.flush()
            cls.vieja, cls.activa = r1.id, r2.id
            ex = Extraccion(nombre_archivo="x.pdf", exitoso=True); db.add(ex); db.flush()
            for m in ("regla", "regla", "no_encontrado"):
                db.add(CampoExtraido(extraccion_id=ex.id, nombre_campo="rfc", metodo=m, regla_id=r2.id))
            db.commit()

    def test_login_limita_intentos_y_rutas_piden_sesion(self):
        os.environ.setdefault("AUTH_PASSWORD", "clave-de-prueba")
        from api.routers import auth
        app = FastAPI(); app.include_router(auth.router)
        app.include_router(entrenamiento.router, dependencies=[Depends(auth.verificar_sesion)])
        c = TestClient(app)
        self.assertEqual(c.get("/entrenamiento/subramos/1/cobertura").status_code, 401)  # sin sesión
        auth._fallos.clear()
        codes = [c.post("/auth/login", json={"password": "mal", "usuario": "x"}).status_code for _ in range(6)]
        self.assertEqual(codes, [401] * 5 + [429])
        auth._fallos.clear()

    def test_integracion_401_antes_que_422_y_rechaza_no_pdf(self):
        from api.routers.integraciones.base import crear_router_integracion
        app = FastAPI(); app.include_router(crear_router_integracion("t", "k"))
        c = TestClient(app)
        self.assertEqual(c.post("/integraciones/t/cola", data={}).status_code, 401)  # sin llave y sin cuerpo
        r = c.post("/integraciones/t/cola", headers={"X-API-Key": "k"}, data={"ticket_id": "T1"},
                   files=[("archivos", ("a.pdf", b"no soy pdf", "application/pdf"))])
        self.assertEqual(r.status_code, 400)

    def test_restaurar_deja_una_sola_activa(self):
        self.assertTrue(self.c.post(f"/entrenamiento/reglas-lote/{self.vieja}/restaurar").json()["ok"])
        with SessionLocal() as db:
            act = [r.id for r in db.query(ReglaExtraccion).filter_by(subramo_id=self.sub, nombre_campo="rfc", activo=True)]
        self.assertEqual(act, [self.vieja])

    def test_metricas_reglas_produccion(self):
        filas = self.c.get("/metricas/reglas?minimo=3").json()
        self.assertEqual((filas[0]["aciertos"], filas[0]["intentos"]), (2, 3))

    def test_uso_ia_se_registra(self):
        class Fake:
            class messages:
                @staticmethod
                def create(**kw):
                    return SimpleNamespace(usage=SimpleNamespace(input_tokens=10, output_tokens=5))
        ClienteMedido(Fake, "prueba").messages.create(model="m")
        fila = [f for f in self.c.get("/metricas/ia").json() if f["origen"] == "prueba"][0]
        self.assertEqual((fila["llamadas"], fila["tokens_in"], fila["tokens_out"]), (1, 10, 5))

    def test_agente_ana_se_da_de_alta_una_sola_vez(self):
        from api.seed.campos_globales import sembrar_agente_ana
        with SessionLocal() as db:
            co = Compania(nombre="ANA Seguros"); db.add(co); db.flush()
            ra = Ramo(nombre="Vehículos", compania_id=co.id); db.add(ra); db.flush()
            sub = Subramo(nombre="Automóviles", ramo_id=ra.id); db.add(sub); db.commit()
            sembrar_agente_ana(db); sembrar_agente_ana(db)
            nombres = sorted(n for (n,) in db.query(CampoDefinido.nombre).filter_by(subramo_id=sub.id))
        self.assertEqual(nombres, ["agente_clave", "agente_nombre"])

    def test_campos_hdi_se_dan_de_alta_una_sola_vez(self):
        from api.seed.campos_globales import sembrar_campos_hdi
        with SessionLocal() as db:
            co = Compania(nombre="HDI Seguros"); db.add(co); db.flush()
            ra = Ramo(nombre="Vehículos", compania_id=co.id); db.add(ra); db.flush()
            sub = Subramo(nombre="Automóviles", ramo_id=ra.id); db.add(sub); db.commit()
            sembrar_campos_hdi(db); sembrar_campos_hdi(db)
            nombres = [n for (n,) in db.query(CampoDefinido.nombre).filter_by(subramo_id=sub.id)]
        self.assertEqual(sorted(nombres), ["agente_clave", "agente_nombre", "direccion_completa"])

    def test_produccion_simula_el_lote_antes_de_activar(self):
        from unittest import mock
        reglas = {"documento": r"documento: (\d)", "desde": r"desde: (\d)", "hasta": r"hasta: (\d)", "prima_total": r"total: (\d)"}
        with SessionLocal() as db:
            co = Compania(nombre="Otra Aseguradora"); db.add(co); db.flush()
            ra = Ramo(nombre="Daños", compania_id=co.id); db.add(ra); db.flush()
            sub = Subramo(nombre="Hogar", ramo_id=ra.id); db.add(sub); db.flush()
            sid = sub.id
            db.add_all([PolizaEntrenamiento(subramo_id=sid, nombre_archivo=f"p{i}", ruta_archivo="/x", entrenado=True,
                                            texto_pdf=f"documento: {i} desde: 1 hasta: 2 total: 3") for i in range(5)])
            db.add_all([ReglaExtraccion(subramo_id=sid, nombre_campo=c, patron_regex=r, activo=True) for c, r in reglas.items()])
            db.commit()
        url = f"/entrenamiento/subramos/{sid}/produccion"
        alta = {"subramo_id": sid, "confianza": "alta"}
        with mock.patch("api.routers.entrenamiento.detectar_con_score", return_value=alta):
            self.assertTrue(self.c.post(url, json={"habilitado": True}).json()["habilitado"])
            self.c.post(url, json={"habilitado": False})
            with SessionLocal() as db:   # una regla deja de funcionar: no se puede activar
                db.query(ReglaExtraccion).filter_by(subramo_id=sid, nombre_campo="hasta").update({"patron_regex": r"zzz (\d)"})
                db.commit()
            r = self.c.post(url, json={"habilitado": True})
            self.assertEqual(r.status_code, 400)
            self.assertIn("Hasta", r.json()["detail"]["razones"][0])
        with mock.patch("api.routers.entrenamiento.detectar_con_score", return_value={"subramo_id": sid, "confianza": "media"}):
            with SessionLocal() as db:
                db.query(ReglaExtraccion).filter_by(subramo_id=sid, nombre_campo="hasta").update({"patron_regex": r"hasta: (\d)"})
                db.commit()
            r = self.c.post(url, json={"habilitado": True})
            self.assertIn("confianza alta", r.json()["detail"]["razones"][0])

    def _lote(self, nombre, textos):
        with SessionLocal() as db:
            co = Compania(nombre=f"Aseg {nombre}"); db.add(co); db.flush()
            ra = Ramo(nombre="Daños", compania_id=co.id); db.add(ra); db.flush()
            sub = Subramo(nombre="Hogar", ramo_id=ra.id); db.add(sub); db.flush()
            ids = []
            for i, t in enumerate(textos):
                pz = PolizaEntrenamiento(subramo_id=sub.id, nombre_archivo=f"{nombre}{i}", ruta_archivo=__file__, texto_pdf=t)
                db.add(pz); db.flush(); ids.append(pz.id)
            db.commit()
            return sub.id, ids

    def test_guardar_regla_valida_en_servidor(self):
        sid, ids = self._lote("regla", ["doc: 1", "doc: 2", "otro: 3"])
        url = f"/entrenamiento/subramos/{sid}/guardar-regla"
        base = {"nombre_campo": "documento", "patron_regex": r"doc: (\d)"}
        self.assertEqual(self.c.post(url, json={**base, "patron_regex": "("}).status_code, 400)
        r = self.c.post(url, json=base)   # cubre 2 de 3: pide confirmar
        self.assertEqual(r.status_code, 409)
        self.assertIn("2 de 3", r.json()["detail"]["motivos"][0])
        guardada = self.c.post(url, json={**base, "forzar": True}).json()   # la cobertura la calcula el servidor
        self.assertEqual((guardada["cobertura"], guardada["total"]), (2, 3))
        # sin regla_base_id (otra persona guardó mientras tanto) se avisa; con el id vigente, no
        motivos = self.c.post(url, json=base).json()["detail"]["motivos"]
        self.assertTrue(any("Otra persona" in m for m in motivos))
        motivos = self.c.post(url, json={**base, "regla_base_id": guardada["regla_id"]}).json()["detail"]["motivos"]
        self.assertFalse(any("Otra persona" in m for m in motivos))

    def test_seleccion_y_terminar_guardan_quien_las_hizo(self):
        import secrets
        from datetime import datetime, timedelta
        from api.models.db_models import SesionAuth, SeleccionCampo
        sid, ids = self._lote("usuario", ["doc: 1"])
        token = secrets.token_hex(8)
        with SessionLocal() as db:
            db.add(SesionAuth(token=token, usuario="Ana", expira_en=datetime.utcnow() + timedelta(days=1)))
            db.commit()
        self.c.cookies.set("lector_session", token)
        try:
            r = self.c.post("/entrenamiento/selecciones", json={"poliza_id": ids[0], "nombre_campo": "documento", "texto_seleccionado": "1"})
            self.assertEqual(r.json()["seleccion"]["usuario"], "Ana")
        finally:
            self.c.cookies.clear()

    def test_aviso_si_el_pdf_parece_de_otro_subramo(self):
        from unittest import mock
        from api.routers.entrenamiento import _aviso_subramo
        with SessionLocal() as db:
            co = Compania(nombre="Aseg aviso"); db.add(co); db.flush()
            ra = Ramo(nombre="Daños", compania_id=co.id); db.add(ra); db.flush()
            sub = Subramo(nombre="Hogar", ramo_id=ra.id); db.add(sub); db.flush()
            det = lambda **k: {"confianza": "alta", "subramo_id": 999, "subramo_nombre": "Otro", "compania_id": co.id, "compania_nombre": "X", **k}
            with mock.patch("api.routers.entrenamiento.detectar_con_score", return_value=det()):
                self.assertIn("subramo Otro", _aviso_subramo("texto", sub, db))
            with mock.patch("api.routers.entrenamiento.detectar_con_score", return_value=det(compania_id=-1)):
                self.assertIn("otra aseguradora", _aviso_subramo("texto", sub, db))
            with mock.patch("api.routers.entrenamiento.detectar_con_score", return_value=det(subramo_id=sub.id)):
                self.assertIsNone(_aviso_subramo("texto", sub, db))
            with mock.patch("api.routers.entrenamiento.detectar_con_score", return_value=det(confianza="baja")):
                self.assertIsNone(_aviso_subramo("texto", sub, db))

    def test_limpieza_de_pdfs_respeta_las_entrenadas(self):
        import sqlite3, tempfile
        import limpiar_pdfs_entrenamiento as lim
        d = tempfile.mkdtemp()
        db = os.path.join(d, "l.db")
        con = sqlite3.connect(db)
        con.execute("create table polizas_entrenamiento (id integer primary key, ruta_archivo text, created_at text, entrenado integer)")
        viejo = "2020-01-01T00:00:00"
        for i, ent in enumerate((0, 1)):
            ruta = os.path.join(d, f"{i}.pdf"); open(ruta, "wb").write(b"x")
            con.execute("insert into polizas_entrenamiento values (?,?,?,?)", (i, ruta, viejo, ent))
        con.commit(); con.close()
        lim.DB_PATH, lim.LOG_PATH = db, os.path.join(d, "log.txt")
        lim.limpiar()
        self.assertFalse(os.path.exists(os.path.join(d, "0.pdf")))   # sin entrenar y vieja: se borra
        self.assertTrue(os.path.exists(os.path.join(d, "1.pdf")))    # entrenada: se conserva

    def test_duplicados_protege_trabajo_del_usuario(self):
        with SessionLocal() as db:
            for i, ent in enumerate((True, False, False)):
                db.add(PolizaEntrenamiento(subramo_id=self.sub, nombre_archivo=f"d{i}", ruta_archivo="/no/existe",
                                           texto_pdf="mismo", sha256="h", entrenado=ent))
            db.commit()
        r = self.c.post(f"/entrenamiento/subramos/{self.sub}/limpiar-duplicados").json()
        self.assertEqual(r, {"borradas": 1, "requieren_revision": 1})


if __name__ == "__main__":
    unittest.main()
