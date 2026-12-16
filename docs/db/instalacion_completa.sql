-- =====================================================================================================================
-- Nexora: instalación COMPLETA desde cero (MySQL 5.6.23+ / 5.7+ / 8.x; MariaDB 10.5+)
-- Prefijo de tablas: nexora_
-- Versión de la estructura: 0016_cuerpos_por_siniestro
--
-- Crea las 16 tablas de Nexora y su tabla de versiones (nexora_alembic_version), ya marcada con la última migración.
-- Llevan el prefijo de arriba las tablas, los índices (ix_), las restricciones únicas (uq_) y las llaves foráneas (fk_).
-- Se corre DENTRO de la base del cliente (no crea ni cambia la base, ni toca otras tablas):
--     mysql -u <usuario_dba> -p --default-character-set=utf8mb4 <base> < instalacion_completa.sql
-- Si ya existe alguna de estas tablas, se detiene en ese punto: esta instalación no sobrescribe nada.
-- Para actualizar una base que ya tiene Nexora, usa los scripts de actualizaciones/ (ver LEEME.md).
--
-- Fechas en UTC (Nexora conecta con time_zone = '+00:00'). Juego de caracteres utf8mb4 (acentos, ñ, emojis).
-- MySQL 5.6.23+: ninguna columna de un índice pasa de VARCHAR(191) (767 bytes en utf8mb4), así que no hace falta
-- innodb_large_prefix ni Barracuda. Las columnas JSON son LONGTEXT (5.6 no tiene tipo JSON); Nexora las serializa.
-- Mantener IGUAL a los modelos (backend/app/db/modelos.py): lo revisa backend/tests/test_db_esquema.py.
-- =====================================================================================================================

SET NAMES utf8mb4;

-- 1. USUARIOS ---------------------------------------------------------------------------------------------------------
CREATE TABLE `nexora_usuarios` (
  `id`                BIGINT       NOT NULL AUTO_INCREMENT PRIMARY KEY COMMENT 'Identificador del usuario',
  `usuario`           VARCHAR(80)  NOT NULL COMMENT 'Nombre para iniciar sesión (único, en minúsculas)',
  `nombre`            VARCHAR(150) NOT NULL COMMENT 'Nombre completo que se muestra en pantalla',
  `correo`            VARCHAR(191) NULL COMMENT 'Correo para iniciar sesión (único, sin espacios y en minúsculas); NULL en usuarios antiguos sin correo o eliminados',
  `hash_contrasena`   VARCHAR(255) NOT NULL COMMENT 'Contraseña cifrada con argon2 (nunca en texto plano)',
  `rol`               VARCHAR(20)  NOT NULL DEFAULT 'operador' COMMENT 'Rol: admin u operador',
  `activo`            BOOLEAN      NOT NULL DEFAULT TRUE COMMENT 'Si puede iniciar sesión (1) o está dado de baja (0)',
  `ultimo_acceso`     DATETIME     NULL COMMENT 'Último inicio de sesión correcto (UTC)',
  `creado`            DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT 'Fecha de alta (UTC)',
  `actualizado`       DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT 'Último cambio del renglón (UTC)',
  `intentos_fallidos` INT          NOT NULL DEFAULT 0 COMMENT 'Intentos de contraseña fallidos seguidos (a los 5 se bloquea)',
  `bloqueado_hasta`   DATETIME     NULL COMMENT 'Bloqueo temporal por intentos fallidos, hasta esta hora (UTC)',
  `totp_secreto`      TEXT         NULL COMMENT 'Secreto del doble factor (TOTP), cifrado con NEXORA_LLAVE_CIFRADO',
  `totp_activo`       BOOLEAN      NOT NULL DEFAULT FALSE COMMENT 'Si el usuario tiene activado el doble factor',
  `totp_ultimo_paso`  BIGINT       NULL COMMENT 'Último código de doble factor usado: no se acepta dos veces',
  `codigos_respaldo`  LONGTEXT     NULL COMMENT 'JSON (texto): sha256 de los códigos de respaldo sin usar (cada uno sirve una vez)',
  `superadmin`        BOOLEAN      NOT NULL DEFAULT FALSE COMMENT 'El primer administrador: no se puede eliminar, dar de baja ni cambiarle el rol',
  `eliminado_en`      DATETIME     NULL COMMENT 'Borrado lógico: cuándo se eliminó (UTC). NULL = no eliminado',
  CONSTRAINT `nexora_uq_usuarios_usuario` UNIQUE (`usuario`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Nexora: usuarios del login. Cada usuario tiene sus propias cuentas de correo';
CREATE UNIQUE INDEX `nexora_ix_usuarios_correo` ON `nexora_usuarios` (`correo`);

-- 2. CUENTAS_CORREO ---------------------------------------------------------------------------------------------------
CREATE TABLE `nexora_cuentas_correo` (
  `id`                 BIGINT       NOT NULL AUTO_INCREMENT PRIMARY KEY COMMENT 'Identificador de la cuenta',
  `usuario_id`         BIGINT       NOT NULL COMMENT 'Usuario dueño de la cuenta (nexora_usuarios.id)',
  `proveedor`          VARCHAR(10)  NOT NULL COMMENT 'Tipo de buzón: gmail o imap',
  `correo`             VARCHAR(191) NOT NULL COMMENT 'Dirección de correo del buzón',
  `servidor_imap`      VARCHAR(255) NULL COMMENT 'Servidor IMAP (solo cuentas imap)',
  `puerto_imap`        INT          NULL COMMENT 'Puerto del servidor IMAP (solo cuentas imap)',
  `credencial_cifrada` TEXT         NOT NULL COMMENT 'Token OAuth o contraseña IMAP, cifrada con Fernet (llave en el .env)',
  `automatico_activo`  BOOLEAN      NOT NULL DEFAULT FALSE COMMENT 'Si la extracción automática revisa este buzón',
  `ultima_revision`    DATETIME     NULL COMMENT 'Última revisión automática del buzón (UTC)',
  `activo`             BOOLEAN      NOT NULL DEFAULT TRUE COMMENT 'Si la cuenta está en uso (0 = dada de baja)',
  `creado`             DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT 'Fecha de alta (UTC)',
  `actualizado`        DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT 'Último cambio del renglón (UTC)',
  CONSTRAINT `nexora_fk_cuentas_usuario` FOREIGN KEY (`usuario_id`) REFERENCES `nexora_usuarios`(`id`),
  CONSTRAINT `nexora_uq_cuentas_usuario_correo` UNIQUE (`usuario_id`, `correo`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Nexora: buzones de correo de cada usuario, con la credencial cifrada';

-- 3. DOCUMENTOS -------------------------------------------------------------------------------------------------------
CREATE TABLE `nexora_documentos` (
  `id`             BIGINT       NOT NULL AUTO_INCREMENT PRIMARY KEY COMMENT 'Identificador del documento',
  `cuenta_id`      BIGINT       NOT NULL COMMENT 'Buzón donde llegó (nexora_cuentas_correo.id)',
  `message_id`     VARCHAR(191) NOT NULL COMMENT 'Identificador del correo en el buzón',
  `part_id`        VARCHAR(100) NOT NULL COMMENT 'Identificador del adjunto dentro del correo',
  `remitente`      VARCHAR(255) NULL COMMENT 'Quién envió el correo',
  `asunto`         VARCHAR(500) NULL COMMENT 'Asunto del correo',
  `fecha_correo`   DATETIME     NULL COMMENT 'Fecha del correo (UTC)',
  `nombre_archivo` VARCHAR(255) NOT NULL COMMENT 'Nombre del archivo adjunto',
  `ruta_original`  VARCHAR(500) NOT NULL COMMENT 'Ruta del archivo en disco: storage/originales/<cuenta>/<aaaa>/<mm>/<sha256>.<ext>',
  `sha256`         CHAR(64)     NOT NULL COMMENT 'Huella sha256 del archivo (detecta duplicados)',
  `tamano_bytes`   BIGINT       NULL COMMENT 'Tamaño del archivo en bytes',
  `tipo`           VARCHAR(10)  NULL COMMENT 'Tipo de documento: EC, A, G, F, RF...',
  `aseguradora`    VARCHAR(150) NULL COMMENT 'Aseguradora detectada',
  `estructura`     VARCHAR(150) NULL COMMENT 'Nombre o id de la estructura de extracción usada',
  `version`        INT          NULL COMMENT 'Versión de la estructura usada',
  `modo`           VARCHAR(10)  NULL COMMENT 'Cómo se extrajo: manual o ia',
  `estado`         VARCHAR(30)  NOT NULL DEFAULT 'leido' COMMENT 'leido, extraido, requiere_revision, captura_manual, enviado o error',
  `motivo`         VARCHAR(50)  NULL COMMENT 'Por qué no se extrajo: pdf_protegido, pdf_danado, pdf_escaneado...',
  `datos`          LONGTEXT     NULL COMMENT 'JSON (texto): resultado de la extracción (mismo formato que SaveData)',
  `creado`         DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT 'Fecha de alta (UTC)',
  `actualizado`    DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT 'Último cambio del renglón (UTC)',
  `recepcion`      LONGTEXT     NULL COMMENT 'JSON (texto): datos de la recepción: attachment_id, mime, diagnóstico y bandeja',
  CONSTRAINT `nexora_fk_documentos_cuenta` FOREIGN KEY (`cuenta_id`) REFERENCES `nexora_cuentas_correo`(`id`),
  CONSTRAINT `nexora_uq_documentos_adjunto` UNIQUE (`cuenta_id`, `message_id`, `part_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Nexora: cada adjunto recibido. El archivo vive en disco y aquí su ruta y sus datos';
CREATE INDEX `nexora_ix_documentos_estado` ON `nexora_documentos` (`estado`);
CREATE INDEX `nexora_ix_documentos_sha256` ON `nexora_documentos` (`sha256`);
CREATE INDEX `nexora_ix_documentos_tipo`   ON `nexora_documentos` (`tipo`, `aseguradora`);

-- 4. ENVIOS -----------------------------------------------------------------------------------------------------------
CREATE TABLE `nexora_envios` (
  `id`             BIGINT      NOT NULL AUTO_INCREMENT PRIMARY KEY COMMENT 'Identificador del intento de envío',
  `documento_id`   BIGINT      NOT NULL COMMENT 'Documento enviado (nexora_documentos.id)',
  `usuario_id`     BIGINT      NULL COMMENT 'Quién lo envió (nexora_usuarios.id); vacío si fue automático',
  `origen`         VARCHAR(15) NOT NULL COMMENT 'De dónde salió: automatico, configurar o manual',
  `estado`         VARCHAR(15) NOT NULL COMMENT 'enviado, pendiente, error, incierto o no_enviado',
  `intento`        INT         NOT NULL DEFAULT 1 COMMENT 'Número de intento para el mismo documento (1, 2, 3...)',
  `codigo_http`    INT         NULL COMMENT 'Código HTTP que respondió SaveData',
  `respuesta`      TEXT        NULL COMMENT 'Respuesta de SaveData',
  `datos_enviados` LONGTEXT    NULL COMMENT 'JSON (texto): copia exacta de lo que se mandó',
  `fecha`          DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT 'Fecha del intento (UTC)',
  CONSTRAINT `nexora_fk_envios_documento` FOREIGN KEY (`documento_id`) REFERENCES `nexora_documentos`(`id`),
  CONSTRAINT `nexora_fk_envios_usuario`   FOREIGN KEY (`usuario_id`)   REFERENCES `nexora_usuarios`(`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Nexora: cada intento de envío de un documento a SaveData';
CREATE INDEX `nexora_ix_envios_documento` ON `nexora_envios` (`documento_id`, `fecha`);
CREATE INDEX `nexora_ix_envios_estado`    ON `nexora_envios` (`estado`);

-- 5. EVENTOS ----------------------------------------------------------------------------------------------------------
CREATE TABLE `nexora_eventos` (
  `id`           BIGINT        NOT NULL AUTO_INCREMENT PRIMARY KEY COMMENT 'Identificador del evento',
  `documento_id` BIGINT        NULL COMMENT 'Documento relacionado (nexora_documentos.id); vacío en eventos de cuenta',
  `cuenta_id`    BIGINT        NULL COMMENT 'Buzón relacionado (nexora_cuentas_correo.id)',
  `usuario_id`   BIGINT        NULL COMMENT 'Usuario que lo provocó (nexora_usuarios.id)',
  `etapa`        VARCHAR(15)   NOT NULL COMMENT 'lectura, diagnostico, extraccion, envio, reproceso o login',
  `resultado`    VARCHAR(10)   NOT NULL COMMENT 'ok, aviso o error',
  `codigo`       VARCHAR(50)   NULL COMMENT 'Código del evento: pdf_protegido, sin_conexion, campo_faltante...',
  `mensaje`      VARCHAR(1000) NULL COMMENT 'Descripción para la persona que revisa',
  `fecha`        DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT 'Cuándo ocurrió (UTC)',
  `origen`       VARCHAR(15)   NULL COMMENT 'automatico, manual, reprocesar o configurar',
  `detalle`      LONGTEXT      NULL COMMENT 'JSON (texto): datos pequeños del evento',
  CONSTRAINT `nexora_fk_eventos_documento` FOREIGN KEY (`documento_id`) REFERENCES `nexora_documentos`(`id`),
  CONSTRAINT `nexora_fk_eventos_cuenta`    FOREIGN KEY (`cuenta_id`)    REFERENCES `nexora_cuentas_correo`(`id`),
  CONSTRAINT `nexora_fk_eventos_usuario`   FOREIGN KEY (`usuario_id`)   REFERENCES `nexora_usuarios`(`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Nexora: bitácora de todo el proceso, para revisar fallas y reprocesar';
CREATE INDEX `nexora_ix_eventos_documento` ON `nexora_eventos` (`documento_id`, `fecha`);
CREATE INDEX `nexora_ix_eventos_fecha`     ON `nexora_eventos` (`fecha`);
CREATE INDEX `nexora_ix_eventos_codigo`    ON `nexora_eventos` (`codigo`);

-- 6. SESIONES ---------------------------------------------------------------------------------------------------------
CREATE TABLE `nexora_sesiones` (
  `id`               BIGINT       NOT NULL AUTO_INCREMENT PRIMARY KEY COMMENT 'Identificador de la sesión',
  `token_hash`       CHAR(64)     NOT NULL COMMENT 'sha256 del token de la cookie (el token no se guarda)',
  `usuario_id`       BIGINT       NOT NULL COMMENT 'Usuario de la sesión (nexora_usuarios.id)',
  `estado`           VARCHAR(20)  NOT NULL DEFAULT 'activa' COMMENT 'activa, falta_codigo o falta_configurar (doble factor)',
  `creada`           DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT 'Inicio de la sesión (UTC)',
  `ultima_actividad` DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT 'Última actividad (UTC): vence tras 15 min sin actividad por defecto (tope absoluto desde creada: 8 h)',
  `ip`               VARCHAR(45)  NULL COMMENT 'Dirección IP desde donde se inició',
  `agente`           VARCHAR(255) NULL COMMENT 'Navegador desde donde se inició',
  CONSTRAINT `nexora_uq_sesiones_token`   UNIQUE (`token_hash`),
  CONSTRAINT `nexora_fk_sesiones_usuario` FOREIGN KEY (`usuario_id`) REFERENCES `nexora_usuarios`(`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Nexora: sesiones abiertas del login';
CREATE INDEX `nexora_ix_sesiones_usuario`   ON `nexora_sesiones` (`usuario_id`);
CREATE INDEX `nexora_ix_sesiones_actividad` ON `nexora_sesiones` (`ultima_actividad`);

-- 7. PESTAÑAS POR USUARIO -------------------------------------------------------------------------------------------
CREATE TABLE `nexora_usuario_pestanas` (
  `id`         BIGINT      NOT NULL AUTO_INCREMENT PRIMARY KEY COMMENT 'Identificador del renglón',
  `usuario_id` BIGINT      NOT NULL COMMENT 'Operador al que se le da la pestaña (nexora_usuarios.id); los administradores ven todas',
  `pestana`    VARCHAR(40) NOT NULL COMMENT 'Id de la pestaña del catálogo (src/compartido/pestanas.json): correos, extraccion, captura, envios, config.*, imap',
  `creado`     DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT 'Cuándo se asignó (UTC)',
  CONSTRAINT `nexora_uq_usuario_pestanas`         UNIQUE (`usuario_id`, `pestana`),
  CONSTRAINT `nexora_fk_usuario_pestanas_usuario` FOREIGN KEY (`usuario_id`) REFERENCES `nexora_usuarios`(`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Nexora: pestañas que ve cada operador (permisos por pestaña)';
CREATE INDEX `nexora_ix_usuario_pestanas_usuario` ON `nexora_usuario_pestanas` (`usuario_id`);

-- 8. CONECTORES (a dónde se mandan los datos de los documentos) ------------------------------------------------------
CREATE TABLE `nexora_conectores` (
  `id`               BIGINT        NOT NULL AUTO_INCREMENT PRIMARY KEY COMMENT 'Identificador del renglón',
  `clave`            VARCHAR(40)   NOT NULL COMMENT 'Id del conector en la API y en los tipos de documento (conector-savedata, conector-…)',
  `nombre`           VARCHAR(80)   NOT NULL COMMENT 'Nombre que se muestra (único, sin distinguir mayúsculas)',
  `url`              VARCHAR(2000) NULL COMMENT 'URL del servicio; NULL con usa_savedata_url = toma SAVEDATA_URL del backend',
  `usa_savedata_url` BOOLEAN       NOT NULL DEFAULT FALSE COMMENT 'Solo SaveData: sin URL propia usa SAVEDATA_URL (se lee en cada envío)',
  `metodo`           VARCHAR(6)    NOT NULL DEFAULT 'POST' COMMENT 'Método HTTP: POST, GET o PUT',
  `headers`          LONGTEXT      NULL COMMENT 'JSON (texto): headers [{clave, sensible, valor | valor_cifrado}]; los sensibles cifrados con NEXORA_LLAVE_CIFRADO',
  `formato`          VARCHAR(4)    NOT NULL DEFAULT 'json' COMMENT 'Formato del cuerpo: json o xml',
  `envolver`         BOOLEAN       NOT NULL DEFAULT FALSE COMMENT 'Enviar el cuerpo serializado como texto dentro de un campo (así funciona SaveData)',
  `campo_envoltura`  VARCHAR(60)   NOT NULL DEFAULT 'data' COMMENT 'Nombre del campo que lleva el cuerpo como texto',
  `validar_code`     BOOLEAN       NOT NULL DEFAULT FALSE COMMENT 'La respuesta JSON trae code: 200 éxito, 404 el registro ya no existe',
  `activo`           BOOLEAN       NOT NULL DEFAULT TRUE COMMENT 'Si se le envía (1) o está desactivado (0)',
  `predeterminado`   BOOLEAN       NOT NULL DEFAULT FALSE COMMENT 'El conector SaveData que crea la migración (configuración de siempre)',
  `por_defecto`      BOOLEAN       NOT NULL DEFAULT FALSE COMMENT 'El conector al que se envía cuando el tipo de documento no elige uno (solo uno en 1)',
  `creado`           DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT 'Fecha de alta (UTC)',
  `actualizado`      DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT 'Último cambio del renglón (UTC)',
  CONSTRAINT `nexora_uq_conectores_clave`  UNIQUE (`clave`),
  CONSTRAINT `nexora_uq_conectores_nombre` UNIQUE (`nombre`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Nexora: conectores, servicios que reciben los datos de los documentos (SaveData y otros)';
-- El conector SaveData de siempre: POST, JSON dentro de "data", valida el code y toma la URL de SAVEDATA_URL (Nexora la
-- escribe en la URL del conector al arrancar). Es el conector «Por defecto».
INSERT INTO `nexora_conectores` (`clave`, `nombre`, `url`, `usa_savedata_url`, `metodo`, `headers`, `formato`, `envolver`, `campo_envoltura`, `validar_code`, `activo`, `predeterminado`, `por_defecto`)
VALUES ('conector-savedata', 'SaveData', NULL, TRUE, 'POST', '[]', 'json', TRUE, 'data', TRUE, TRUE, TRUE, TRUE);

-- 9. ESTRUCTURA DEL CUERPO POR TIPO DE DOCUMENTO (mapeo manual) y sus versiones ---------------------------------------
CREATE TABLE `nexora_cuerpos` (
  `id`             BIGINT       NOT NULL AUTO_INCREMENT PRIMARY KEY COMMENT 'Identificador del renglón',
  `cuenta`         VARCHAR(191) NOT NULL COMMENT 'Correo de la cuenta dueña de los tipos de documento',
  `tipo_id`        VARCHAR(40)  NOT NULL COMMENT 'Id del tipo de documento (tipo-ec, tipo-…)',
  `siniestro`      VARCHAR(40)  NOT NULL DEFAULT '' COMMENT 'Aviso de siniestro: clave del tipo de siniestro (sin-gmm…); vacío = la estructura del tipo de documento (compartida)',
  `conector_id`    BIGINT       NULL COMMENT 'Conector al que se envían los documentos de este tipo (nexora_conectores.id); NULL = sin elegir',
  `raiz_xml`       VARCHAR(60)  NOT NULL DEFAULT 'Documento' COMMENT 'Etiqueta raíz cuando el conector manda XML',
  `version_activa` INT          NULL COMMENT 'Número de la versión de la estructura que se usa al enviar (v1, v2…)',
  `creado`         DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT 'Fecha de alta (UTC)',
  `actualizado`    DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT 'Último cambio del renglón (UTC)',
  CONSTRAINT `nexora_uq_cuerpos_tipo_siniestro` UNIQUE (`cuenta`, `tipo_id`, `siniestro`),
  CONSTRAINT `nexora_fk_cuerpos_conector`  FOREIGN KEY (`conector_id`) REFERENCES `nexora_conectores`(`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Nexora: estructura del cuerpo que se envía por cada tipo de documento (conector y versión activa)';
CREATE INDEX `nexora_ix_cuerpos_conector` ON `nexora_cuerpos` (`conector_id`);

CREATE TABLE `nexora_cuerpo_versiones` (
  `id`         BIGINT       NOT NULL AUTO_INCREMENT PRIMARY KEY COMMENT 'Identificador del renglón',
  `cuerpo_id`  BIGINT       NOT NULL COMMENT 'Estructura a la que pertenece (nexora_cuerpos.id)',
  `numero`     INT          NOT NULL COMMENT 'Número de versión: 1, 2, 3…',
  `estructura` LONGTEXT     NOT NULL COMMENT 'JSON (texto): árbol de propiedades y el origen de cada valor (campo, fijo o dato del sistema)',
  `nota`       VARCHAR(300) NULL COMMENT 'Qué cambió en esta versión',
  `creado`     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT 'Cuándo se guardó (UTC)',
  CONSTRAINT `nexora_uq_cuerpo_versiones`        UNIQUE (`cuerpo_id`, `numero`),
  CONSTRAINT `nexora_fk_cuerpo_versiones_cuerpo` FOREIGN KEY (`cuerpo_id`) REFERENCES `nexora_cuerpos`(`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Nexora: versiones de la estructura del cuerpo (propiedades, objetos, listas y de dónde sale cada valor)';

-- 10. CATÁLOGO DE TIPOS DE SINIESTRO (Aviso de siniestro) y la plantilla versionada de cada uno ------------------------
-- El catálogo inicial («Colisión» y «Sin clasificar») lo crea Nexora por cuenta la primera vez que lo lee.
CREATE TABLE `nexora_tipos_siniestro` (
  `id`             BIGINT       NOT NULL AUTO_INCREMENT PRIMARY KEY COMMENT 'Identificador del renglón',
  `cuenta`         VARCHAR(191) NOT NULL COMMENT 'Correo de la cuenta dueña del catálogo',
  `clave`          VARCHAR(40)  NOT NULL COMMENT 'Id público del tipo de siniestro (sin-colision, sin-…)',
  `nombre`         VARCHAR(80)  NOT NULL COMMENT 'Nombre del tipo de siniestro (Colisión, Robo…)',
  `palabras_clave` LONGTEXT     NOT NULL COMMENT 'JSON (texto): palabras que lo detectan en el asunto o el cuerpo del correo',
  `activo`         BOOLEAN      NOT NULL DEFAULT TRUE COMMENT 'Si se usa para detectar (1) o está desactivado (0)',
  `sistema`        BOOLEAN      NOT NULL DEFAULT FALSE COMMENT '1 = «Sin clasificar»: el que recibe los avisos sin tipo; no se desactiva',
  `orden`          INT          NOT NULL DEFAULT 0 COMMENT 'Orden en pantalla',
  `version_activa` INT          NULL COMMENT 'Versión de la plantilla que se llena (v1, v2…); NULL = sin plantilla todavía',
  `creado`         DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT 'Fecha de alta (UTC)',
  `actualizado`    DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT 'Último cambio del renglón (UTC)',
  CONSTRAINT `nexora_uq_tipos_siniestro_clave`  UNIQUE (`cuenta`, `clave`),
  CONSTRAINT `nexora_uq_tipos_siniestro_nombre` UNIQUE (`cuenta`, `nombre`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Nexora: catálogo de tipos de siniestro del Aviso de siniestro (palabras clave y plantilla vinculada)';

CREATE TABLE `nexora_tipo_siniestro_versiones` (
  `id`                BIGINT       NOT NULL AUTO_INCREMENT PRIMARY KEY COMMENT 'Identificador del renglón',
  `tipo_siniestro_id` BIGINT       NOT NULL COMMENT 'Tipo de siniestro al que pertenece (nexora_tipos_siniestro.id)',
  `numero`            INT          NOT NULL COMMENT 'Número de versión: 1, 2, 3…',
  `campos`            LONGTEXT     NOT NULL COMMENT 'JSON (texto): campos de la plantilla [{id, nombre, alcance, origen}]',
  `origen`            VARCHAR(20)  NOT NULL DEFAULT 'manual' COMMENT 'Quién la creó: ia (primer correo), manual o migrado',
  `nota`              VARCHAR(300) NULL COMMENT 'Qué cambió en esta versión',
  `creado`            DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT 'Cuándo se guardó (UTC)',
  CONSTRAINT `nexora_uq_tipo_siniestro_versiones` UNIQUE (`tipo_siniestro_id`, `numero`),
  CONSTRAINT `nexora_fk_tipo_siniestro_versiones` FOREIGN KEY (`tipo_siniestro_id`) REFERENCES `nexora_tipos_siniestro`(`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Nexora: versiones de la plantilla de cada tipo de siniestro (los campos que se llenan)';

-- 11. REGISTRO DE LLAMADAS A LA IA (Alembic 0012) --------------------------------------------------------------------
-- Un renglón por intento. Nunca guarda contenido de documentos, prompts, respuestas ni la API key.
CREATE TABLE `nexora_ia_llamadas` (
  `id`           BIGINT       NOT NULL AUTO_INCREMENT PRIMARY KEY COMMENT 'Identificador del renglón',
  `fecha`        DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT 'Cuándo terminó el intento (UTC)',
  `proveedor`    VARCHAR(20)  NOT NULL COMMENT 'Proveedor de IA: gemini',
  `modelo`       VARCHAR(100) NOT NULL COMMENT 'Modelo que se llamó (gemini-3.1-flash-lite…)',
  `operacion`    VARCHAR(20)  NOT NULL COMMENT 'extraccion, clasificacion, campo, estructura, prueba o modelos',
  `intento`      INT          NOT NULL DEFAULT 1 COMMENT 'Número de intento con ese modelo: 1, 2, 3',
  `milisegundos` INT          NOT NULL COMMENT 'Duración del intento en milisegundos',
  `resultado`    VARCHAR(10)  NOT NULL COMMENT 'ok o error',
  `codigo`       VARCHAR(40)  NULL COMMENT 'Código del error: authentication, model_unavailable, unavailable, quota, timeout…',
  `estado_http`  INT          NULL COMMENT 'Estado HTTP que respondió el proveedor (401, 404, 429, 503…), si lo hubo',
  `detalle`      LONGTEXT     NULL COMMENT 'JSON (texto): tokens de entrada, salida y razonamiento. Nunca contenido ni la API key'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Nexora: registro de llamadas a la IA (un renglón por intento, sin contenido de documentos ni llaves)';
CREATE INDEX `nexora_ix_ia_llamadas_fecha` ON `nexora_ia_llamadas` (`fecha`);
CREATE INDEX `nexora_ix_ia_llamadas_modelo` ON `nexora_ia_llamadas` (`proveedor`, `modelo`, `fecha`);

-- 12. MODELOS DE IA DESCARTADOS (Alembic 0013) -----------------------------------------------------------------------
-- Modelos que respondieron 404 o ya no están en la lista del proveedor: no se intentan en cada documento.
CREATE TABLE `nexora_ia_modelos_descartados` (
  `id`        BIGINT       NOT NULL AUTO_INCREMENT PRIMARY KEY COMMENT 'Identificador del renglón',
  `proveedor` VARCHAR(20)  NOT NULL COMMENT 'Proveedor de IA: gemini',
  `modelo`    VARCHAR(100) NOT NULL COMMENT 'Modelo que ya no se intenta (gemini-2.5-flash-lite…)',
  `codigo`    VARCHAR(40)  NOT NULL DEFAULT 'model_unavailable' COMMENT 'Por qué: model_unavailable (respondió 404) o retirado (ya no está en la lista del proveedor)',
  `motivo`    VARCHAR(300) NULL COMMENT 'Mensaje del error, sin la API key',
  `creado`    DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT 'Cuándo se descartó (UTC)',
  CONSTRAINT `nexora_uq_ia_modelos_descartados` UNIQUE (`proveedor`, `modelo`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Nexora: modelos de IA no disponibles (404 o retirados), se limpia al cambiar de llave o de proveedor';

-- 13. PROVEEDORES DE IA (Alembic 0014) -------------------------------------------------------------------------------
-- Un renglón por proveedor de IA (uno solo activo, lo cuida Nexora): llave cifrada, modelo, respaldos y estado.
CREATE TABLE `nexora_ia_proveedores` (
  `id`              BIGINT       NOT NULL AUTO_INCREMENT PRIMARY KEY COMMENT 'Identificador del renglón',
  `proveedor`       VARCHAR(20)  NOT NULL COMMENT 'Proveedor de IA: gemini',
  `activo`          BOOLEAN      NOT NULL DEFAULT FALSE COMMENT 'El proveedor que usa la extracción (solo uno en 1)',
  `habilitado`      BOOLEAN      NOT NULL DEFAULT FALSE COMMENT 'Si la IA está encendida (0 tras «Desconectar»)',
  `api_key_cifrada` TEXT         NULL COMMENT 'API key cifrada con Fernet (NEXORA_LLAVE_CIFRADO); nunca en texto plano',
  `modelo`          VARCHAR(100) NULL COMMENT 'Modelo principal (gemini-flash-lite-latest…)',
  `respaldos`       LONGTEXT     NULL COMMENT 'JSON (texto): hasta 2 modelos de respaldo, en orden; NULL = los del servidor (GEMINI_FALLBACK_MODELS)',
  `estado`          VARCHAR(30)  NOT NULL DEFAULT 'sin_probar' COMMENT 'sin_probar, ok o llave_invalida (el proveedor respondió 401/403: aviso en pantalla)',
  `estado_mensaje`  VARCHAR(300) NULL COMMENT 'Motivo del estado, sin la API key',
  `estado_fecha`    DATETIME     NULL COMMENT 'Cuándo cambió el estado (UTC)',
  `opciones`        LONGTEXT     NULL COMMENT 'JSON (texto): otras opciones (comparar automáticamente, pruebas de cada modelo con la huella de la key)',
  `creado`          DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT 'Cuándo se creó (UTC)',
  `actualizado`     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT 'Último cambio (UTC)',
  CONSTRAINT `nexora_uq_ia_proveedores` UNIQUE (`proveedor`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Nexora: proveedores de IA (uno solo activo), con su llave cifrada, modelo, respaldos y estado';

-- 14. CORREOS VISTOS (Alembic 0015) ---------------------------------------------------------------------------------
-- Qué correos ya abrió cada usuario en Nexora (no cambia el leído del buzón). message_id = '*' es el corte «todos vistos»;
-- con usuario_id = -1, el corte inicial de la cuenta (los correos que ya existían empiezan como vistos).
CREATE TABLE `nexora_correos_vistos` (
  `id`         BIGINT       NOT NULL AUTO_INCREMENT PRIMARY KEY COMMENT 'Identificador del renglón',
  `usuario_id` BIGINT       NOT NULL COMMENT 'Usuario (id de usuarios); 0 = sin sesión (sistema); -1 = corte inicial de la cuenta',
  `cuenta`     VARCHAR(64)  NOT NULL COMMENT 'Cuenta de correo (huella del correo de la cuenta, como cuentaId)',
  `message_id` VARCHAR(255) NOT NULL COMMENT 'Message-ID del correo (o el id de Nexora si no trae); * = corte',
  `huella`     CHAR(64)     NOT NULL COMMENT 'SHA-256 de message_id (para el índice único)',
  `visto`      DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT 'Cuándo lo abrió (o fecha del corte) (UTC)',
  CONSTRAINT `nexora_uq_correos_vistos` UNIQUE (`usuario_id`, `cuenta`, `huella`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Nexora: correos que cada usuario ya abrió en Nexora (no cambia el leído del buzón) y su corte «todos vistos»';

-- 15. VERSIÓN DE LA ESTRUCTURA (Alembic) ------------------------------------------------------------------------------
CREATE TABLE `nexora_alembic_version` (
  `version_num` VARCHAR(32) NOT NULL COMMENT 'Última migración aplicada a las tablas de Nexora',
  CONSTRAINT `nexora_alembic_version_pkc` PRIMARY KEY (`version_num`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Nexora: versión instalada de la estructura (la usa Alembic)';
INSERT INTO `nexora_alembic_version` (`version_num`) VALUES ('0016_cuerpos_por_siniestro');
