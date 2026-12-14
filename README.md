<div align="center">

# Lacre

### Tu entrega, bajo sello.

**Bóveda criptográfica de entrega condicional mediante pagos verificados.**

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688?logo=fastapi&logoColor=white)
![Encryption](https://img.shields.io/badge/Encryption-AES--256--GCM-9B1C26)
![Docker](https://img.shields.io/badge/Deployment-Docker-2496ED?logo=docker&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/Database-PostgreSQL-336791?logo=postgresql&logoColor=white)
![Pey](https://img.shields.io/badge/Payments-Pey%20%7C%20CoDi-0068ED)
![Security](https://img.shields.io/badge/Security-By%20Design-0F766E)
![Tests](https://img.shields.io/badge/Tests-19%2F19%20Passed-238636)
![Render](https://img.shields.io/badge/Render-Deployed-46E3B7?logo=render&logoColor=black)

### Adiós capturas falsas. Tu entrega, bajo sello.

[**Aplicación pública**](https://lacre-m6ub.onrender.com)
 ·
[**Health Check**](https://lacre-m6ub.onrender.com/health)
 ·
[**Documentación de Pey**](https://docs.pey.mx/)

**Proyecto desarrollado para Hackatón México 2026.**

</div>

---

## Índice

- [El problema](#el-problema)
- [Nuestra solución](#nuestra-solución)
- [Propuesta de valor](#propuesta-de-valor)
- [Cómo funciona](#cómo-funciona)
- [Arquitectura](#arquitectura)
- [Seguridad por diseño](#seguridad-por-diseño)
- [Integración bancaria con Pey](#integración-bancaria-con-pey)
- [Informática forense](#informática-forense)
- [Stack tecnológico](#stack-tecnológico)
- [Estructura del proyecto](#estructura-del-proyecto)
- [Instalación local](#instalación-local)
- [Variables de entorno](#variables-de-entorno)
- [Ejecutar Lacre](#ejecutar-lacre)
- [Demostración para el jurado](#demostración-para-el-jurado)
- [Pruebas automatizadas](#pruebas-automatizadas)
- [Docker](#docker)
- [Despliegue en Render](#despliegue-en-render)
- [Estado del proyecto](#estado-del-proyecto)
- [Limitaciones actuales](#limitaciones-actuales)
- [Trabajo futuro](#trabajo-futuro)

---

## El problema

Las capturas de transferencias bancarias pueden falsificarse.

Los vendedores independientes, profesionales, emprendedores y pequeños negocios necesitan entregar archivos, productos y servicios sin depender de comprobantes visuales manipulables.

En una transacción convencional, el vendedor suele confiar en una captura de pantalla enviada por el comprador como evidencia de pago. Sin embargo, una imagen no demuestra que una transferencia haya sido realizada, procesada o acreditada correctamente.

Esta situación genera riesgos como:

- Entrega de productos sin haber recibido el pago.
- Comprobantes bancarios falsificados.
- Manipulación de imágenes y documentos.
- Pérdidas económicas.
- Conflictos entre compradores y vendedores.
- Ausencia de evidencia técnica verificable.
- Liberación anticipada de contenido digital.

Lacre aborda este problema sustituyendo la confianza en comprobantes visuales por la verificación técnica de eventos de pago autenticados.

## Nuestra solución

Lacre protege una entrega mediante un sello criptográfico cuya liberación depende de que el servidor procese una confirmación de pago autenticada y comercialmente válida.

La plataforma vincula tres elementos:

1. Protección criptográfica del contenido.
2. Confirmación autenticada del pago.
3. Evidencia verificable de las operaciones realizadas.

### Modalidades de entrega

| Modalidad | Funcionamiento |
|---|---|
| Entrega digital | El archivo original se cifra mediante AES-256-GCM. El comprador únicamente puede consultar una vista previa protegida antes del pago. |
| Entrega física | El comprador obtiene un PIN de seis dígitos y un pase QR dinámico después de la confirmación del pago. |
| Pago verificado | Integración con la API oficial de Pey para generar cobros CoDi y recibir confirmaciones autenticadas. |
| Evidencia forense | Cadena de eventos autenticada y reporte de integridad exportable en JSON. |
| Actualización en tiempo real | Los paneles reciben cambios de estado mediante Server-Sent Events. |

Lacre no libera una entrega por la presentación de una captura de pantalla, sino por el procesamiento de un evento de pago válido.

## Propuesta de valor

- **Confianza verificable:** la autorización de entrega depende de una confirmación de pago autenticada.
- **Protección del contenido:** los archivos originales permanecen cifrados hasta que se autoriza su descarga.
- **Prevención de entregas duplicadas:** las operaciones de pago y canje incorporan mecanismos de idempotencia.
- **Trazabilidad:** las operaciones relevantes se incorporan a una cadena de auditoría criptográfica.
- **Accesibilidad:** el flujo de creación y consulta de entregas no requiere una cuenta de usuario tradicional en Lacre.
- **Experiencia en tiempo real:** los paneles se actualizan automáticamente cuando cambia el estado de una entrega.
- **Sin comisión propia de Lacre:** sujeto a las condiciones comerciales y tarifas aplicables del proveedor de pagos.

Lacre no funciona como una institución bancaria ni como un servicio de custodia de dinero.

Los pagos se procesan mediante la infraestructura del proveedor y se destinan a la cuenta CoDi asociada a la credencial configurada.

## Cómo funciona

### Entrega digital

1. El vendedor crea una entrega blindada.
2. Lacre valida el formato del archivo original.
3. El servidor calcula su huella SHA-256.
4. El contenido original se cifra mediante AES-256-GCM.
5. Se genera una vista previa con marca de agua.
6. El vendedor comparte el enlace de la entrega.
7. El comprador genera un cobro CoDi.
8. Pey notifica al servidor mediante un webhook autenticado.
9. Lacre verifica la firma, el identificador del cobro y el importe.
10. El servidor autoriza la descarga del archivo original.
11. Las operaciones relevantes quedan registradas en la cadena forense.

### Entrega física

1. El vendedor registra el producto o servicio.
2. El comprador genera y realiza el pago CoDi.
3. Lacre procesa la confirmación autenticada.
4. El comprador recibe un PIN de seis dígitos y un QR dinámico.
5. El vendedor valida uno de los mecanismos de entrega.
6. El trato se marca como entregado.
7. El pase no puede utilizarse nuevamente.

### Estados del trato

```mermaid
stateDiagram-v2
    [*] --> CREATED

    CREATED --> PENDING_PAYMENT: Generar cobro
    PENDING_PAYMENT --> PAID: Pago autenticado
    PAID --> DELIVERED: Entrega autorizada

    CREATED --> EXPIRED: Expiracion
    PENDING_PAYMENT --> EXPIRED: Expiracion

    PAID --> PAID: Pago adicional ignorado
    DELIVERED --> DELIVERED: Pago adicional ignorado

    EXPIRED --> [*]
    DELIVERED --> [*]
```

## Arquitectura

Lacre utiliza una arquitectura modular basada en servicios, con separación entre la interfaz, la lógica de negocio, la seguridad criptográfica, la persistencia y la integración bancaria.

```mermaid
flowchart TB

    subgraph CLIENTES["Usuarios"]
        V["Vendedor"]
        C["Comprador"]
    end

    subgraph RENDER["Render - HTTPS - Docker"]

        WEB["Interfaz Web<br/>HTML5 · CSS3 · JavaScript"]

        API["API REST<br/>FastAPI + Uvicorn"]

        SECURITY["Capa de Seguridad<br/>CSRF · Cookies · Rate Limiting"]

        DEALS["Servicio de Entregas<br/>Validacion y Estados"]

        PAYMENTS["Servicio de Pagos<br/>Pey Client"]

        WEBHOOK["Verificador de Webhooks<br/>HMAC-SHA256"]

        CRYPTO["Motor Criptografico<br/>AES-256-GCM · HKDF"]

        FORENSICS["Motor Forense<br/>Cadena HMAC-SHA256"]

        SSE["Bus de Eventos<br/>Server-Sent Events"]

        VAULT[("Boveda Digital<br/>Archivos Cifrados")]

        PREVIEW[("Vistas Previas<br/>Marca de Agua")]

    end

    subgraph PERSISTENCIA["Persistencia"]
        DB[("PostgreSQL<br/>Tratos · Pagos · Auditoria")]
    end

    subgraph EXTERNO["Infraestructura de Pagos"]
        PEY["API Oficial de Pey"]
        CODI["CoDi"]
        BANK["Aplicacion Bancaria"]
    end

    V --> WEB
    C --> WEB

    WEB --> API
    API --> SECURITY
    SECURITY --> DEALS

    DEALS --> CRYPTO
    CRYPTO --> VAULT
    DEALS --> PREVIEW

    DEALS --> PAYMENTS
    PAYMENTS -->|"POST /codi/qr"| PEY

    PEY --> CODI
    CODI <--> BANK

    PEY -->|"codi.qr.payment_received"| WEBHOOK

    WEBHOOK -->|"Pago verificado"| DEALS

    DEALS --> DB
    DEALS --> FORENSICS
    FORENSICS --> DB

    DEALS --> SSE
    SSE -->|"Actualizacion en tiempo real"| WEB

    classDef lacre fill:#941d2c,stroke:#701320,color:#ffffff
    classDef secure fill:#0f766e,stroke:#115e59,color:#ffffff
    classDef payment fill:#0068ed,stroke:#004fb5,color:#ffffff
    classDef database fill:#336791,stroke:#244966,color:#ffffff
    classDef neutral fill:#555555,stroke:#333333,color:#ffffff

    class WEB,API,DEALS lacre
    class SECURITY,CRYPTO,FORENSICS,WEBHOOK secure
    class PEY,CODI,BANK,PAYMENTS payment
    class DB database
    class VAULT,PREVIEW,SSE neutral
```

### Flujo de confirmación de pago

```mermaid
sequenceDiagram
    actor V as Vendedor
    actor C as Comprador
    participant L as Lacre
    participant D as PostgreSQL
    participant P as Pey
    participant B as Banco / CoDi

    V->>L: Crear entrega blindada
    L->>L: Validar y proteger contenido
    L->>D: Registrar trato
    L-->>V: Enlace de entrega

    V-->>C: Compartir enlace
    C->>L: Consultar entrega
    L-->>C: Vista previa protegida

    C->>L: Generar cobro CoDi
    L->>P: POST /codi/qr
    P-->>L: ID y qrString
    L-->>C: Mostrar QR CoDi

    C->>B: Autorizar pago
    B-->>P: Confirmacion bancaria

    P->>L: Webhook firmado

    L->>L: Verificar firma y timestamp
    L->>L: Validar importe e identificador

    alt Pago valido y pendiente
        L->>D: Registrar pago y actualizar estado
        L->>D: Agregar evento forense
        L-->>P: HTTP 200
        L-->>C: SSE - Entrega autorizada
        L-->>V: SSE - Pago confirmado
    else Pago adicional valido
        L->>D: Registrar pago adicional
        L->>D: DUPLICATE_PAYMENT_IGNORED
        L-->>P: HTTP 200
    else Pago invalido
        L-->>P: Rechazar solicitud
    end

    C->>L: Solicitar entrega autorizada
    L-->>C: Original o pase de entrega
```

## Seguridad por diseño

La seguridad constituye un componente central de Lacre y no una funcionalidad añadida posteriormente.

| Control | Implementación |
|---|---|
| Confidencialidad | AES-256-GCM |
| Separación de claves | HKDF-SHA256 |
| Identidad del archivo | SHA-256 |
| Autenticación de webhooks | Standard Webhooks y HMAC-SHA256 |
| Comparación de secretos | Comparaciones en tiempo constante |
| Protección anti-replay | Ventana temporal e idempotencia |
| Validación comercial | Identificador del cobro, importe y moneda |
| Precisión monetaria | Enteros y Decimal, sin operaciones float |
| Autenticación del vendedor | Cookie firmada HttpOnly |
| Protección de cookies | SameSite y Secure en producción |
| Protección CSRF | Validación de origen y encabezado explícito |
| Mitigación de XSS | Content Security Policy restrictiva |
| Protección contra clickjacking | X-Frame-Options y frame-ancestors |
| Hardening de archivos | Magic bytes, Pillow y pypdf |
| Entrega digital | Tokens de descarga firmados y temporales |
| Entrega física | PIN protegido mediante HMAC |
| QR de entrega | Token dinámico autenticado de 30 segundos |
| Fuerza bruta | Bloqueo tras cinco intentos incorrectos de PIN |
| Pagos duplicados | Idempotencia y registro de pagos adicionales |
| Auditoría | Cadena autenticada mediante HMAC-SHA256 |
| Minimización de datos | Expiración y purga de archivos |
| Contenedores | Ejecución mediante usuario no-root |
| Comunicaciones | HTTPS en producción |
| Secretos | Variables de entorno independientes |
| Entornos | Simulador prohibido en producción |

### Cifrado de archivos

Los archivos originales se almacenan cifrados mediante AES-256-GCM.

La implementación utiliza:

- Clave maestra de 256 bits.
- Derivación de claves mediante HKDF-SHA256.
- Nonces criptográficamente aleatorios.
- Datos autenticados adicionales (AAD).
- Verificación de integridad durante el descifrado.
- Separación entre archivos originales y vistas previas.

```mermaid
flowchart LR

    A["Archivo original"] --> B["Validacion de formato"]

    B --> C["SHA-256"]
    B --> D["AES-256-GCM"]
    B --> E["Vista previa"]

    K["Clave maestra"] --> H["HKDF-SHA256"]
    H --> D

    D --> F[("Archivo .enc")]
    E --> G["Marca de agua"]

    G --> I["Comprador antes del pago"]

    F --> J["Descifrado autorizado"]
    P["Pago verificado"] --> J

    J --> L["Archivo original"]

    classDef secure fill:#0f766e,stroke:#115e59,color:#ffffff
    classDef lacre fill:#941d2c,stroke:#701320,color:#ffffff

    class D,H,F,J secure
    class P,L lacre
```

La huella SHA-256 identifica el contenido original, mientras que AES-GCM protege su confidencialidad y autenticidad criptográfica.

## Integración bancaria con Pey

Lacre implementa la integración con la API oficial de Pey para generar cobros CoDi y procesar confirmaciones de pago autenticadas.

### Contrato de integración

| Elemento | Implementación |
|---|---|
| Proveedor | Pey |
| Infraestructura de pago | CoDi |
| API base | `https://api.pey.mx` |
| Creación de cobros | `POST /codi/qr` |
| Autenticación | Bearer Token |
| Identificador del cobro | `id` |
| Contenido del QR | `qrString` |
| Evento de confirmación | `codi.qr.payment_received` |
| Identificador del pago | `transactionId` |
| Referencia al cobro | `codiQrId` |
| Endpoint receptor | `POST /api/webhooks/pey` |
| Verificación de firma | Standard Webhooks |
| Algoritmo de autenticación | HMAC-SHA256 |

Documentación oficial:

- https://docs.pey.mx/
- https://docs.pey.mx/docs/api/create-qr/
- https://docs.pey.mx/docs/webhooks/codi/qr/

### Precisión monetaria

Lacre evita operaciones de punto flotante para representar cantidades monetarias.

Internamente, los importes se almacenan como centavos enteros.

Al generar un cobro, se convierten a pesos mediante `Decimal`.

Al recibir una confirmación, el importe se convierte nuevamente a centavos enteros exactos y se compara con el valor registrado en el trato.

Ejemplo:

```text
Importe comercial: $0.01 MXN

Representación interna:
amount_cents = 1

Importe enviado a Pey:
0.01

Importe recibido:
Decimal("0.01")

Conversión:
1 centavo

Validación:
1 == 1
```

Esta estrategia evita errores de redondeo asociados con las operaciones de punto flotante.

### Verificación de webhooks

Antes de autorizar una entrega, Lacre verifica:

1. La autenticidad criptográfica de la solicitud.
2. La firma HMAC-SHA256.
3. La vigencia temporal del webhook.
4. El identificador del evento.
5. El identificador de la transacción.
6. La correspondencia entre el cobro y el trato.
7. La coincidencia exacta del importe.
8. La moneda correspondiente a la operación CoDi.
9. El estado actual de la entrega.
10. La existencia de confirmaciones procesadas anteriormente.

Una solicitud inválida no autoriza la liberación del contenido.

### Protección contra pagos adicionales

Un mismo QR CoDi puede recibir más de un pago antes de su expiración.

Lacre diferencia entre:

- La retransmisión de un webhook previamente recibido.
- Una transacción bancaria adicional asociada al mismo QR.

Cuando llega un pago adicional válido para una entrega que ya se encuentra en estado `PAID` o `DELIVERED`, Lacre:

1. Registra el evento recibido.
2. Conserva el estado actual del trato.
3. Evita una segunda liberación de la entrega.
4. Registra el evento forense `DUPLICATE_PAYMENT_IGNORED`.
5. Responde con HTTP 200 para evitar reintentos innecesarios.

Los pagos adicionales requieren conciliación independiente. Lacre no ejecuta automáticamente devoluciones bancarias.

### Entornos de operación

| Característica | Desarrollo | Producción |
|---|---|---|
| Simulador local | Permitido | Prohibido |
| Credenciales reales de Pey | No requeridas | Obligatorias |
| Transferencias bancarias | Simuladas | Reales |
| Base de datos | SQLite o PostgreSQL | PostgreSQL recomendado |
| HTTPS | Opcional en localhost | Obligatorio |
| Cookies Secure | No obligatorio | Obligatorio |

### Validación bancaria

El contrato oficial de Pey se encuentra implementado y cubierto por pruebas automatizadas.

La validación bancaria de extremo a extremo mediante una transferencia real constituye la última etapa de comprobación operativa.

El importe mínimo interno de Lacre es de $0.01 MXN, sujeto a los importes admitidos por Pey y la institución bancaria participante.

Una confirmación simulada no constituye evidencia de una transferencia bancaria real.

## Informática forense

Lacre incorpora un mecanismo de auditoría criptográfica para registrar operaciones relevantes durante el ciclo de vida de una entrega.

Cada evento incluye información como:

- Identificador del trato.
- Número de secuencia.
- Tipo de evento.
- Actor asociado.
- Marca temporal UTC.
- Resumen de la operación.
- Huella criptográfica del contenido del evento.
- Hash del evento anterior.
- Código de autenticación del evento actual.

### Cadena de integridad

```mermaid
flowchart LR

    G["Genesis Hash"] --> A["Evento 1<br/>HMAC-SHA256"]
    A --> B["Evento 2<br/>HMAC-SHA256"]
    B --> C["Evento 3<br/>HMAC-SHA256"]
    C --> D["Evento N<br/>HMAC-SHA256"]

    K["Clave forense derivada"] -.-> A
    K -.-> B
    K -.-> C
    K -.-> D

    classDef secure fill:#0f766e,stroke:#115e59,color:#ffffff
    class A,B,C,D secure
```

Cada evento se vincula criptográficamente con el anterior.

Si un registro es modificado sin disponer de la clave correspondiente, el verificador puede detectar una inconsistencia en la cadena.

### Reporte de integridad

El vendedor puede consultar y exportar un reporte de verificación en formato JSON.

El reporte contiene información como:

- Identificador de la entrega.
- Resultado de la verificación.
- Número total de eventos.
- Secuencia donde se detectó una inconsistencia.
- SHA-256 del archivo original, cuando corresponda.
- Fecha de verificación.
- Eventos registrados.

Ejemplo ilustrativo:

```json
{
  "issuer": "Lacre",
  "chain_valid": true,
  "broken_at_seq": null,
  "total_events": 4
}
```

### Alcance de la evidencia

La cadena forense permite detectar modificaciones de registros mientras las claves criptográficas permanezcan protegidas.

No constituye por sí sola:

- Una certificación emitida por un tercero independiente.
- Una firma digital de no repudio.
- Una garantía de conservación indefinida de evidencia.
- Un mecanismo capaz de detectar todos los truncamientos de la cadena.
- Una prueba jurídica definitiva de una transacción.

La evidencia generada debe interpretarse considerando estas limitaciones.

## Stack tecnológico

| Categoría | Tecnologías |
|---|---|
| Lenguaje | Python 3.12 |
| Backend | FastAPI |
| Servidor ASGI | Uvicorn |
| ORM | SQLAlchemy |
| Base de datos local | SQLite |
| Base de datos en la nube | PostgreSQL |
| Driver PostgreSQL | Psycopg 3 |
| Criptografía | Cryptography |
| Procesamiento de imágenes | Pillow |
| Procesamiento de PDF | pypdf |
| Generación de documentos | ReportLab |
| Cliente HTTP | HTTPX |
| Plantillas | Jinja2 |
| Frontend | HTML5, CSS3 y JavaScript |
| Eventos en tiempo real | Server-Sent Events |
| Pagos | Pey y CoDi |
| Pruebas | Pytest |
| Contenedores | Docker |
| Despliegue | Render |
| Control de versiones | Git y GitHub |

## Estructura del proyecto

```text
lacre/
├── app/
│   ├── config.py
│   ├── database.py
│   ├── models.py
│   ├── schemas.py
│   ├── main.py
│   │
│   ├── security/
│   │   ├── auth.py
│   │   ├── crypto.py
│   │   ├── forensics.py
│   │   └── webhooks.py
│   │
│   ├── services/
│   │   ├── files.py
│   │   └── pey_client.py
│   │
│   ├── routes/
│   │   ├── deals.py
│   │   └── webhooks.py
│   │
│   ├── static/
│   │   ├── css/
│   │   │   └── styles.css
│   │   └── js/
│   │       ├── app.js
│   │       └── qrcode.min.js
│   │
│   └── templates/
│       ├── base.html
│       ├── index.html
│       ├── buyer.html
│       └── seller.html
│
├── tests/
│   ├── conftest.py
│   └── test_security.py
│
├── storage/
│   ├── vault/
│   └── previews/
│
├── .dockerignore
├── .env.example
├── .gitignore
├── requirements.txt
├── Dockerfile
├── render.yaml
└── README.md
```

La estructura anterior muestra los principales componentes del proyecto.

Los directorios de almacenamiento, las bases de datos locales y los secretos se excluyen del control de versiones.

## Instalación local

### Requisitos

- Python 3.12.
- Git.
- Entorno virtual de Python.
- Docker, opcional.
- Credenciales de Pey, únicamente para operación bancaria real.

### 1. Clonar el repositorio

```bash
git clone https://github.com/Dkrxchelita13/lacre.git

cd lacre
```

### 2. Crear un entorno virtual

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

### 3. Instalar dependencias

```bash
python -m pip install --upgrade pip

python -m pip install -r requirements.txt
```

Verificar dependencias:

```bash
python -m pip check
```

### 4. Crear la configuración local

```bash
cp .env.example .env
```

### 5. Generar secretos independientes

Generar la clave maestra de 256 bits:

```bash
python -c "import secrets,base64; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"
```

Generar el secreto de firma:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Asignar los resultados a:

- `VAULT_MASTER_KEY`
- `SIGNING_SECRET_KEY`

Generar un secreto independiente para los webhooks del simulador local:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Asignar el resultado a `PEY_WEBHOOK_SECRET` para desarrollo.

En producción debe utilizarse el secreto real proporcionado por Pey.

No reutilizar secretos entre entornos.

No reemplazar claves existentes sin considerar previamente la recuperación de archivos cifrados, la validez de sesiones y la integridad de los registros históricos.

## Variables de entorno

| Variable | Propósito |
|---|---|
| `ENV` | Entorno development o production |
| `APP_BASE_URL` | URL pública de Lacre |
| `DATABASE_URL` | Conexión SQLite o PostgreSQL |
| `VAULT_MASTER_KEY` | Clave maestra de 256 bits |
| `SIGNING_SECRET_KEY` | Secreto independiente de firma |
| `PEY_API_KEY` | Credencial oficial de Pey |
| `PEY_WEBHOOK_SECRET` | Secreto de autenticación de webhooks |
| `PEY_API_BASE_URL` | URL base de la API de Pey |
| `PEY_CREATE_CHARGE_PATH` | Ruta de creación de cobros |
| `ALLOW_LOCAL_SIMULATOR` | Habilitación del simulador local |
| `MAX_UPLOAD_MB` | Tamaño máximo de archivos |
| `MAX_PDF_PAGES` | Límite de páginas PDF |
| `DEFAULT_TTL_HOURS` | Vigencia predeterminada |
| `LACRE_RATE_LIMIT_ENABLED` | Control del rate limiting |

### Configuración del proveedor

```dotenv
PEY_API_BASE_URL=https://api.pey.mx
PEY_CREATE_CHARGE_PATH=/codi/qr
```

### Configuración local

```dotenv
ENV=development
APP_BASE_URL=http://127.0.0.1:8000
ALLOW_LOCAL_SIMULATOR=true
DATABASE_URL=sqlite:///./clavetrato.db
```

Completar los secretos generados anteriormente dentro del archivo `.env`.

### Configuración de producción

```dotenv
ENV=production
APP_BASE_URL=https://lacre-m6ub.onrender.com
ALLOW_LOCAL_SIMULATOR=false
PEY_API_BASE_URL=https://api.pey.mx
PEY_CREATE_CHARGE_PATH=/codi/qr
LACRE_RATE_LIMIT_ENABLED=1
```

Las credenciales de PostgreSQL, Pey y los secretos criptográficos deben configurarse directamente en el entorno de despliegue.

Nunca publicar:

- Archivos `.env`.
- Credenciales de PostgreSQL.
- API Keys de Pey.
- Secretos de webhooks.
- Claves criptográficas.
- Bases de datos locales.
- Archivos de la bóveda.
- Secretos de acceso del vendedor.

## Ejecutar Lacre

Activar el entorno virtual y ejecutar:

```bash
export ENV=development
export ALLOW_LOCAL_SIMULATOR=true

python -m uvicorn app.main:app \
  --reload \
  --host 127.0.0.1 \
  --port 8000
```

### Endpoints locales

| Recurso | URL |
|---|---|
| Aplicación | http://127.0.0.1:8000 |
| Swagger | http://127.0.0.1:8000/docs |
| Health check | http://127.0.0.1:8000/health |

Verificar el estado del servidor:

```bash
curl http://127.0.0.1:8000/health
```

Respuesta esperada:

```json
{
  "status": "ok",
  "app": "Lacre"
}
```

## Demostración para el jurado

### Aplicación pública

**https://lacre-m6ub.onrender.com**

La aplicación se encuentra desplegada en Render mediante Docker y PostgreSQL.

El despliegue público está configurado en modo producción, con el simulador local deshabilitado.

### Demostración digital

1. Abrir la aplicación.
2. Seleccionar **Cargar Demo $0.01 MXN**.
3. Crear una entrega blindada.
4. Abrir los paneles del comprador y vendedor.
5. Verificar que el original permanezca protegido.
6. Generar el cobro CoDi.
7. Realizar el pago, si las credenciales y la integración bancaria están operativas.
8. Observar la actualización automática mediante SSE.
9. Descargar el archivo original autorizado.
10. Consultar el reporte de integridad forense.

### Demostración física

1. Crear una entrega en modalidad física.
2. Generar el cobro correspondiente.
3. Procesar una confirmación de pago válida.
4. Consultar el PIN y el QR dinámico.
5. Validar el pase desde el panel del vendedor.
6. Comprobar que el pase no pueda utilizarse nuevamente.
7. Consultar la evidencia forense.

### Demostración local sin dinero real

Para evaluar el flujo completo sin realizar transferencias bancarias, ejecutar Lacre en desarrollo con:

```dotenv
ENV=development
ALLOW_LOCAL_SIMULATOR=true
```

El simulador permite reproducir el proceso de confirmación y entrega utilizando webhooks firmados localmente.

El simulador no realiza transferencias bancarias reales y está prohibido en producción.

## Pruebas automatizadas

Lacre cuenta con una suite de pruebas de integración y seguridad desarrollada mediante Pytest.

Las pruebas utilizan:

- Claves criptográficas aleatorias.
- Una base de datos temporal.
- Una copia aislada de la aplicación.
- Archivos de prueba generados localmente.
- Webhooks firmados de prueba.
- Respuestas HTTP simuladas para verificar el contrato de Pey.

### Ejecutar pruebas

```bash
python -m pip install -r requirements.txt

python -m pytest -v
```

### Resultado obtenido

```text
============================= test session starts =============================

collected 19 items

tests/test_security.py::test_download_before_payment_is_forbidden PASSED
tests/test_security.py::test_invalid_download_token_is_forbidden[invalid] PASSED
tests/test_security.py::test_invalid_download_token_is_forbidden[tampered] PASSED
tests/test_security.py::test_vault_encryption_at_rest PASSED
tests/test_security.py::test_disguised_html_upload_is_rejected PASSED
tests/test_security.py::test_seller_authentication_and_secret_isolation PASSED
tests/test_security.py::test_mutation_without_csrf_is_rejected PASSED
tests/test_security.py::test_webhook_security[invalid_signature-401] PASSED
tests/test_security.py::test_webhook_security[expired_timestamp-401] PASSED
tests/test_security.py::test_webhook_security[wrong_amount-422] PASSED
tests/test_security.py::test_webhook_security[wrong_currency-422] PASSED
tests/test_security.py::test_webhook_idempotency PASSED
tests/test_security.py::test_pin_lock_after_five_failed_attempts PASSED
tests/test_security.py::test_handoff_can_only_be_redeemed_once PASSED
tests/test_security.py::test_forensic_chain_detects_database_tampering PASSED
tests/test_security.py::test_pey_additional_payment[False] PASSED
tests/test_security.py::test_pey_additional_payment[True] PASSED
tests/test_security.py::test_pey_exact_amounts PASSED
tests/test_security.py::test_pey_create_qr_contract PASSED

======================== 19 passed, 1 warning in 6.48s ========================
```

Resultado registrado el 14 de diciembre de 2026.

La advertencia corresponde a una deprecación relacionada con HTTPX y Starlette TestClient. No produjo fallos en las pruebas.

### Cobertura funcional de la suite

| Escenario | Resultado |
|---|---|
| Descarga antes del pago | Bloqueada |
| Token inválido | Rechazado |
| Token manipulado | Rechazado |
| Cifrado en reposo | Verificado |
| HTML disfrazado como archivo permitido | Rechazado |
| Aislamiento del vendedor | Verificado |
| Solicitudes sin protección CSRF | Rechazadas |
| Firma de webhook inválida | Rechazada |
| Timestamp expirado | Rechazado |
| Importe incorrecto | Rechazado |
| Moneda incorrecta | Rechazada |
| Retransmisión de webhook | Controlada |
| Fuerza bruta de PIN | Bloqueada |
| Doble canje físico | Bloqueado |
| Manipulación de registros forenses | Detectada |
| Pago adicional antes de la entrega | Controlado |
| Pago adicional después de la entrega | Controlado |
| Conversión monetaria exacta | Verificada |
| Contrato de creación de QR de Pey | Verificado mediante MockTransport |

**Resultado: 19 de 19 pruebas aprobadas.**

Las pruebas no utilizan credenciales bancarias reales ni realizan transferencias.

La aprobación de la suite no sustituye una auditoría de seguridad independiente ni una validación bancaria real.

## Docker

Lacre utiliza Docker para garantizar un entorno de ejecución reproducible.

### Construir la imagen

```bash
docker build -t lacre:local .
```

### Ejecutar en Windows con Git Bash

```bash
MSYS_NO_PATHCONV=1 docker run --rm \
  --name lacre \
  -p 127.0.0.1:8001:8000 \
  --env-file .env \
  -e ENV=development \
  -e ALLOW_LOCAL_SIMULATOR=true \
  -e APP_BASE_URL=http://127.0.0.1:8001 \
  -e PEY_CREATE_CHARGE_PATH=/codi/qr \
  -e DATABASE_URL=sqlite:////app/storage/lacre.db \
  -v lacre-storage:/app/storage \
  lacre:local
```

### Ejecutar en Linux o macOS

```bash
docker run --rm \
  --name lacre \
  -p 127.0.0.1:8001:8000 \
  --env-file .env \
  -e ENV=development \
  -e ALLOW_LOCAL_SIMULATOR=true \
  -e APP_BASE_URL=http://127.0.0.1:8001 \
  -e PEY_CREATE_CHARGE_PATH=/codi/qr \
  -e DATABASE_URL=sqlite:////app/storage/lacre.db \
  -v lacre-storage:/app/storage \
  lacre:local
```

Abrir:

```text
http://127.0.0.1:8001
```

### Verificar el contenedor

```bash
docker ps

docker logs lacre

docker exec lacre id

curl http://127.0.0.1:8001/health
```

### Características del contenedor

- Imagen base Python 3.12 Slim.
- Usuario de ejecución no-root.
- Health check integrado.
- Exclusión de secretos mediante `.dockerignore`.
- Almacenamiento mediante volumen Docker.
- Un único worker para conservar el funcionamiento del bus SSE en memoria.
- Directorios de almacenamiento con permisos restrictivos.

La construcción de la imagen, el arranque del contenedor y el health check fueron validados localmente.

## Despliegue en Render

### Aplicación desplegada

| Componente | Configuración |
|---|---|
| Plataforma | Render |
| Runtime | Docker |
| Rama | main |
| Backend | FastAPI |
| Base de datos | PostgreSQL |
| Comunicaciones | HTTPS |
| Entorno | production |
| Simulador | Deshabilitado |
| Health check | `/health` |

### URLs públicas

- Aplicación: https://lacre-m6ub.onrender.com
- Health check: https://lacre-m6ub.onrender.com/health
- Webhook de Pey: `https://lacre-m6ub.onrender.com/api/webhooks/pey`

### Despliegue manual

1. Publicar el repositorio en GitHub.
2. Crear un proyecto en Render.
3. Crear una instancia PostgreSQL.
4. Crear un Web Service con runtime Docker.
5. Conectar el repositorio y seleccionar la rama `main`.
6. Seleccionar la misma región para el servicio y la base de datos.
7. Configurar las variables de entorno.
8. Configurar `APP_BASE_URL` con la URL pública definitiva.
9. Configurar `/health` como Health Check Path.
10. Configurar las credenciales reales de Pey.
11. Registrar el webhook del proveedor.
12. Verificar la disponibilidad del servicio.

### Despliegue mediante Blueprint

El repositorio incluye un archivo `render.yaml` para facilitar el aprovisionamiento de infraestructura.

La configuración del Blueprint contempla un servicio con almacenamiento persistente, sujeto a los planes y costos aplicables de Render.

El despliegue demostrativo actual utiliza el plan gratuito y fue configurado manualmente.

### Configuración del webhook

Registrar en el portal de Pey:

```text
https://lacre-m6ub.onrender.com/api/webhooks/pey
```

Evento procesado por Lacre:

```text
codi.qr.payment_received
```

El secreto generado por Pey debe configurarse en la variable:

```text
PEY_WEBHOOK_SECRET
```

El endpoint recibe solicitudes HTTP POST.

Una solicitud GET desde el navegador puede responder HTTP 405 Method Not Allowed, lo cual es esperado para esta ruta.

### Verificación del servicio

```bash
curl -i https://lacre-m6ub.onrender.com/health
```

Respuesta esperada:

```http
HTTP/1.1 200 OK
Content-Type: application/json
```

```json
{
  "status": "ok",
  "app": "Lacre"
}
```

### Consideraciones de producción

- Utilizar HTTPS.
- Mantener secretos independientes.
- Deshabilitar el simulador.
- Restringir el acceso a PostgreSQL.
- Utilizar almacenamiento persistente para entregas comerciales.
- Implementar respaldos y recuperación de información.
- No escalar horizontalmente sin sustituir previamente el bus SSE en memoria por un mecanismo distribuido.

## Estado del proyecto

**MVP funcional desplegado en la nube.**

| Componente | Estado |
|---|---|
| Fundamentos y modelos de datos | Implementado |
| Seguridad criptográfica | Implementado |
| Bóveda digital AES-256-GCM | Implementado |
| Vistas previas con marca de agua | Implementado |
| Entrega física mediante PIN | Implementado |
| QR dinámico de entrega | Implementado |
| API REST | Implementado |
| Integración oficial con Pey | Implementado |
| Conversión monetaria exacta | Implementado |
| Protección contra pagos duplicados | Implementado |
| Verificación de webhooks | Implementado |
| Interfaz responsive | Implementado |
| Eventos en tiempo real | Implementado |
| Auditoría criptográfica | Implementado |
| Reporte forense JSON | Implementado |
| Pruebas automatizadas | 19/19 aprobadas |
| Construcción de imagen Docker | Validado |
| Ejecución mediante usuario no-root | Validado |
| Health check del contenedor | Validado |
| PostgreSQL en la nube | Implementado |
| Despliegue público en Render | Operativo |
| Validación bancaria real de extremo a extremo | En proceso |

## Limitaciones actuales

Lacre se presenta como un producto mínimo viable desarrollado para demostrar la viabilidad de una arquitectura de entrega condicional mediante pagos verificados.

### Infraestructura

El despliegue demostrativo utiliza Render Free.

El sistema de archivos del servicio es efímero. Los archivos cifrados y las vistas previas pueden perderse cuando la instancia se reinicia, se suspende o se redespliega.

Los registros almacenados en PostgreSQL son independientes del sistema de archivos del Web Service, pero están sujetos a las condiciones de disponibilidad, conservación y expiración del plan contratado.

Por esta razón, el despliegue gratuito no debe utilizarse para custodiar archivos comerciales irremplazables.

Una implementación comercial requiere almacenamiento persistente, respaldos y mecanismos de recuperación.

### Escalabilidad

El bus de eventos SSE funciona en memoria y está diseñado para una instancia con un único worker.

Una arquitectura distribuida requiere un mecanismo de publicación y suscripción compartido, como Redis Pub/Sub.

### Integración bancaria

La cuenta receptora de los pagos corresponde a la cuenta CoDi vinculada a la credencial de Pey configurada en el servidor.

El MVP no implementa todavía:

- Vinculación bancaria independiente por vendedor.
- Arquitectura multicomercio.
- Distribución automática de fondos.
- Devoluciones automáticas.
- Conciliación bancaria avanzada.

### Seguridad

La implementación incorpora controles criptográficos y pruebas automatizadas, pero no ha sido sometida a una auditoría de seguridad externa independiente.

La cadena forense no sustituye mecanismos de certificación de terceros, almacenamiento inmutable o anclaje externo de evidencia.

La seguridad de los archivos, las sesiones y los registros depende también de la protección de los secretos criptográficos.

## Trabajo futuro

Las siguientes etapas contemplan:

- Validación bancaria de extremo a extremo.
- Almacenamiento persistente de archivos cifrados.
- Integración multicomercio.
- Vinculación de cuentas CoDi por vendedor.
- Conciliación de pagos adicionales.
- Gestión de devoluciones.
- Distribución de eventos mediante Redis.
- Escalabilidad horizontal.
- Monitoreo y alertas de seguridad.
- Políticas automatizadas de respaldo y recuperación.
- Anclaje externo de evidencia forense.
- Auditorías independientes de seguridad.
- Mejoras de accesibilidad y experiencia de usuario.

## Impacto esperado

Lacre busca reducir la dependencia de comprobantes visuales manipulables y proporcionar un mecanismo técnicamente verificable para autorizar entregas.

Sus posibles aplicaciones incluyen:

- Diseñadores gráficos.
- Fotógrafos.
- Profesionales independientes.
- Desarrolladores de software.
- Creadores de contenido.
- Pequeños comercios.
- Emprendedores.
- Prestadores de servicios.
- Vendedores de productos digitales y físicos.

La propuesta combina tecnologías de pago, criptografía aplicada e informática forense para abordar un problema cotidiano de confianza en las transacciones digitales.

## Aviso de seguridad

No publicar credenciales, secretos de acceso, archivos privados ni información bancaria en issues, commits, capturas de pantalla o videos demostrativos.

Si una credencial se expone accidentalmente, debe revocarse o rotarse según corresponda.

La rotación de claves criptográficas debe planificarse considerando la conservación de archivos cifrados y la verificación de registros históricos.

---

<div align="center">

# Lacre

### Tu entrega, bajo sello.

**Seguridad por Diseño · Informática Forense · Pagos Verificados**

Desarrollado para Hackatón México 2026.

[Aplicación pública](https://lacre-m6ub.onrender.com)
 ·
[GitHub](https://github.com/Dkrxchelita13/lacre)
 ·
[Pey](https://docs.pey.mx/)

</div>