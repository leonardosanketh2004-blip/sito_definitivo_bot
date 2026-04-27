-- Tabella utenti aggiornata con supporto Google OAuth
CREATE TABLE IF NOT EXISTS utenti (
    id INT AUTO_INCREMENT PRIMARY KEY,
    username VARCHAR(50) NOT NULL UNIQUE,
    email VARCHAR(100) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NULL,
    google_id VARCHAR(100) NULL UNIQUE,
    foto VARCHAR(255) NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    last_login DATETIME NULL
);

-- Indici per performance
CREATE INDEX idx_username ON utenti(username);
CREATE INDEX idx_email ON utenti(email);
CREATE INDEX idx_google_id ON utenti(google_id);
