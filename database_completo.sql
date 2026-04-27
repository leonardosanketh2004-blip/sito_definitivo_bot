-- ===========================================
-- Database Completo per PrezzoGiusto
-- ===========================================

-- Crea il database se non esiste
CREATE DATABASE IF NOT EXISTS contatti_db CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE contatti_db;

-- ===========================================
-- Tabella UTENTI
-- Supporta login tradizionale e Google OAuth
-- ===========================================
CREATE TABLE IF NOT EXISTS utenti (
    id INT AUTO_INCREMENT PRIMARY KEY,
    username VARCHAR(50) NOT NULL UNIQUE,
    email VARCHAR(100) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NULL,
    google_id VARCHAR(100) NULL UNIQUE,
    foto VARCHAR(255) NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    last_login DATETIME NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Indici per performance
CREATE INDEX idx_username ON utenti(username);
CREATE INDEX idx_email ON utenti(email);
CREATE INDEX idx_google_id ON utenti(google_id);

-- ===========================================
-- Tabella MESSAGGI (Feedback)
-- ===========================================
CREATE TABLE IF NOT EXISTS messaggi (
    id INT AUTO_INCREMENT PRIMARY KEY,
    nome VARCHAR(100) NOT NULL,
    email VARCHAR(100) NOT NULL,
    messaggio TEXT NOT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    letto TINYINT(1) DEFAULT 0
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Indice per data
CREATE INDEX idx_messaggi_data ON messaggi(created_at);

-- ===========================================
-- Tabella SESSIONI (opzionale, per gestione avanzata)
-- ===========================================
CREATE TABLE IF NOT EXISTS sessioni (
    id VARCHAR(128) NOT NULL PRIMARY KEY,
    user_id INT NOT NULL,
    ip_address VARCHAR(45) NULL,
    user_agent VARCHAR(255) NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    expires_at DATETIME NOT NULL,
    FOREIGN KEY (user_id) REFERENCES utenti(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE INDEX idx_sessioni_user ON sessioni(user_id);
CREATE INDEX idx_sessioni_expires ON sessioni(expires_at);

-- ===========================================
-- Messaggio di conferma
-- ===========================================
SELECT 'Database contatti_db creato con successo!' AS messaggio;
