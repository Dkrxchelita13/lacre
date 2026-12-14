# Lacre

### Tu entrega, bajo sello.

**Bóveda criptográfica de entrega condicional mediante pagos verificados.**

![Python](https://img.shields.io/badge/Python-3.12-3776AB)
![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688)
![AES](https://img.shields.io/badge/Encryption-AES--256--GCM-9B1C26)
![Docker](https://img.shields.io/badge/Deployment-Docker-2496ED)
![Security](https://img.shields.io/badge/Security-By%20Design-0F766E)

## El problema

Las capturas de transferencias bancarias pueden falsificarse. Los vendedores independientes, profesionales y pequeños negocios necesitan entregar archivos, productos y servicios sin depender de comprobantes visuales manipulables.

## Nuestra solución

Lacre protege una entrega mediante un sello criptográfico que solo se libera cuando el servidor procesa una confirmación de pago autenticada y comercialmente válida.

- **Entrega digital:** originales cifrados y vistas previas con marca de agua.
- **Entrega física:** PIN de seis dígitos y pase QR dinámico de 30 segundos.
- **Pago verificado:** integración prevista con CoDi mediante Pey.
- **Evidencia forense:** cadena de eventos verificable y certificado JSON.
- **Sin comisión propia de Lacre:** sujeto a las condiciones del proveedor de pagos.

## ¿Cómo funciona?

1. El vendedor crea una entrega blindada.
2. Lacre cifra el contenido y genera un enlace para el comprador.
3. El comprador genera el cobro CoDi.
4. El servidor verifica la autenticidad del webhook y los datos comerciales.
5. El sello se rompe y se habilita la entrega correspondiente.
6. Las operaciones relevantes quedan registradas en la cadena forense.

## Arquitectura

```mermaid
flowchart TD
    A[Vendedor] --> B[FastAPI - Lacre]
    C[Comprador] --> B
    B --> D[Boveda AES-256-GCM]
    B --> E[SQLite / PostgreSQL]
    B --> F[Cliente Pey]
    F --> G[Proveedor de pagos]
    G -->|Webhook firmado| H[Verificacion HMAC]
    H --> I[Validacion comercial e idempotencia]
    I --> E
    I --> J[Entrega condicional]
    J --> K[Auditoria forense]
    J --> L[Eventos SSE]
    L --> A
    L --> C
```

## Seguridad por Diseño

| Control | Implementación |
|---|---|
| Confidencialidad | AES-256-GCM |
| Separación de claves | HKDF-SHA256 |
| Identidad del archivo | SHA-256 |
| Autenticación de webhooks | HMAC-SHA256 |
| Protección anti-replay | Ventana temporal e idempotencia |
| Validación comercial | Identificador, importe y moneda |
| Autenticación del vendedor | Cookie firmada HttpOnly |
| Protección CSRF | Validación de origen y encabezado explícito |
| Prevención XSS | CSP estricta y recursos locales |
| Hardening de archivos | Magic bytes, Pillow y pypdf |
| Entrega física | PIN protegido y QR dinámico |
| Fuerza bruta | Bloqueo tras cinco intentos incorrectos |
| Auditoría | Cadena autenticada mediante HMAC-SHA256 |
| Minimización de datos | Expiración y purga de archivos |
| Contenedores | Usuario no-root |

La cadena forense permite detectar modificaciones de registros mientras las claves permanezcan protegidas. No constituye por sí sola una certificación de terceros, una firma digital de no repudio ni una garantía contra la eliminación completa de evidencia.

## Stack tecnológico

- Python 3.12
- FastAPI y Uvicorn
- SQLAlchemy
- SQLite y PostgreSQL
- Cryptography
- Pillow, pypdf y ReportLab
- Jinja2
- HTML5, CSS3 y JavaScript
- Server-Sent Events
- Pytest
- Docker y Render

## Estructura del proyecto

```text
clavetrato/
├── app/
│   ├── config.py
│   ├── database.py
│   ├── models.py
│   ├── schemas.py
│   ├── main.py
│   ├── security/
│   ├── services/
│   ├── routes/
│   ├── static/
│   └── templates/
├── tests/
│   ├── conftest.py
│   └── test_security.py
├── storage/
│   ├── vault/
│   └── previews/
├── .env.example
├── requirements.txt
├── Dockerfile
├── render.yaml
└── README.md
```

## Instalación local

Requisitos: Python 3.12, Git y un entorno virtual.

```bash
python -m venv .venv
```

Windows con Git Bash:

```bash
source .venv/Scripts/activate
```

Linux o macOS:

```bash
source .venv/bin/activate
```

Instalar dependencias:

```bash
python -m pip install -r requirements.txt
```

Crear la configuración local:

```bash
cp .env.example .env
```

Generar dos secretos independientes:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Asignar el primer resultado a `VAULT_MASTER_KEY` y el segundo a `SIGNING_SECRET_KEY` dentro de `.env`.

No reemplazar estas claves si ya existen entregas cifradas que deban conservarse.

## Variables de entorno

| Variable | Propósito |
|---|---|
| `ENV` | development o production |
| `APP_BASE_URL` | URL pública de Lacre |
| `DATABASE_URL` | Conexión SQLite o PostgreSQL |
| `VAULT_MASTER_KEY` | Clave maestra de 256 bits |
| `SIGNING_SECRET_KEY` | Secreto independiente de firma |
| `PEY_API_KEY` | Credencial del proveedor |
| `PEY_WEBHOOK_SECRET` | Secreto de autenticación de webhooks |
| `PEY_API_BASE_URL` | URL de la API de pagos |
| `PEY_CREATE_CHARGE_PATH` | Ruta de creación de cobros |
| `ALLOW_LOCAL_SIMULATOR` | Habilitación del simulador local |
| `MAX_UPLOAD_MB` | Tamaño máximo de archivos |
| `MAX_PDF_PAGES` | Límite de páginas PDF |
| `DEFAULT_TTL_HOURS` | Vigencia predeterminada |
| `LACRE_RATE_LIMIT_ENABLED` | Control del rate limiting |

Nunca publicar `.env`, claves privadas, bases de datos locales ni archivos de almacenamiento.

## Ejecutar Lacre

```bash
export ENV=development
export ALLOW_LOCAL_SIMULATOR=true

python -m uvicorn app.main:app \
  --reload \
  --host 127.0.0.1 \
  --port 8000
```

Abrir:

- Aplicación: http://127.0.0.1:8000
- Swagger: http://127.0.0.1:8000/docs
- Health check: http://127.0.0.1:8000/health

## Demostración para el jurado

1. Seleccionar **Cargar Demo $0.01 MXN**.
2. Crear una entrega blindada.
3. Abrir los paneles del comprador y vendedor.
4. Generar el cobro y confirmar el pago simulado.
5. Descargar el original o validar el pase físico.
6. Verificar la cadena forense y descargar el certificado.

El simulador no realiza transferencias bancarias reales y está prohibido en producción.

## Pruebas automatizadas

```bash
python -m pip install pytest
python -m pytest -v
```

La suite utiliza claves aleatorias, una base de datos temporal y una copia aislada de la aplicación.

Verifica:

- Descargas anticipadas y tokens manipulados.
- Cifrado real en reposo.
- Rechazo de archivos maliciosos.
- Aislamiento del vendedor y protección CSRF.
- Firmas falsas y ataques de replay.
- Alteraciones de importe y moneda.
- Idempotencia de pagos.
- Bloqueo de PIN y doble canje.
- Detección de manipulación forense.

Las pruebas no utilizan credenciales bancarias ni modifican los archivos reales de la bóveda.

## Docker

Construir la imagen:

```bash
docker build -t lacre:local .
```

Ejecutar en desarrollo:

```bash
docker run --rm \
  --name lacre \
  -p 8000:8000 \
  --env-file .env \
  -e ENV=development \
  -e ALLOW_LOCAL_SIMULATOR=true \
  -e DATABASE_URL=sqlite:////app/storage/lacre.db \
  -v lacre-storage:/app/storage \
  lacre:local
```

El contenedor utiliza un usuario no-root y un solo worker para conservar el funcionamiento del bus SSE en memoria.

## Despliegue en Render

1. Publicar el repositorio en GitHub.
2. Crear un Blueprint en Render.
3. Seleccionar el repositorio que contiene `render.yaml`.
4. Configurar las variables de entorno solicitadas.
5. Configurar PostgreSQL o una base SQLite en almacenamiento persistente.
6. Verificar los permisos del disco y el endpoint `/health`.
7. Configurar el webhook del proveedor en `/api/webhooks/pey`.

En producción es obligatorio utilizar HTTPS, secretos independientes y desactivar el simulador.

No escalar horizontalmente sin sustituir previamente el bus SSE en memoria por un mecanismo distribuido.

## Integración bancaria

La integración local utiliza un contrato provisional de pagos que permite probar la arquitectura completa.

Antes de procesar dinero real se requiere:

- Confirmar el contrato oficial de creación de cobros de Pey.
- Verificar el formato exacto de los webhooks y sus firmas.
- Confirmar las condiciones comerciales y los importes mínimos admitidos.
- Configurar credenciales productivas.
- Ejecutar una prueba bancaria controlada de $0.01 MXN, si el proveedor admite dicho importe.

No se debe interpretar una confirmación simulada como evidencia de una transferencia bancaria real.

## Estado del proyecto

- Fundamentos y modelos de datos.
- Seguridad criptográfica.
- Bóveda digital y servicios de pago.
- API REST y entrega condicional.
- Interfaz responsive y eventos en tiempo real.
- Suite de pruebas automatizadas.
- Configuración de contenedores y despliegue.

La integración bancaria productiva y la ejecución de las pruebas de despliegue constituyen las siguientes validaciones del proyecto.

---

**Lacre — Tu entrega, bajo sello.**

Seguridad por Diseño · Informática Forense · Pagos Verificados