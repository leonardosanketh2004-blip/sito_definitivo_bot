<?php
ini_set('session.cookie_httponly', 1);
ini_set('session.use_only_cookies', 1);
ini_set('session.cookie_samesite', 'Lax');

session_start();

header('Content-Type: application/json');
header('Access-Control-Allow-Origin: *');
header('Access-Control-Allow-Methods: POST');
header('Access-Control-Allow-Credentials', 'true');

$host = "localhost";
$username = "root";
$password = "";
$dbname = "contatti_db";

$conn = new mysqli($host, $username, $password, $dbname);

if ($conn->connect_error) {
    echo json_encode(['success' => false, 'message' => 'Connessione al database fallita.']);
    exit;
}

if ($_SERVER["REQUEST_METHOD"] == "POST") {
    $data = json_decode(file_get_contents('php://input'), true);
    
    $google_id = $conn->real_escape_string($data['google_id'] ?? '');
    $email = $conn->real_escape_string($data['email'] ?? '');
    $nome = $conn->real_escape_string($data['nome'] ?? '');
    $foto = $conn->real_escape_string($data['foto'] ?? '');
    
    if (empty($google_id) || empty($email)) {
        echo json_encode(['success' => false, 'message' => 'Dati Google mancanti.']);
        exit;
    }
    
    // Verifica se l'utente esiste già
    $check = $conn->query("SELECT id, username, email FROM utenti WHERE google_id = '$google_id' OR email = '$email'");
    
    if ($check->num_rows > 0) {
        // Utente esistente - aggiorna Google ID se necessario
        $user = $check->fetch_assoc();
        
        if (empty($user['google_id'])) {
            $conn->query("UPDATE utenti SET google_id = '$google_id', foto = '$foto', last_login = NOW() WHERE id = {$user['id']}");
        } else {
            $conn->query("UPDATE utenti SET last_login = NOW(), foto = '$foto' WHERE id = {$user['id']}");
        }
        
        $_SESSION['user_id'] = $user['id'];
        $_SESSION['username'] = $user['username'];
        $_SESSION['email'] = $user['email'];
        $_SESSION['foto'] = $foto;
        
        session_write_close();
        
        echo json_encode(['success' => true, 'message' => 'Login effettuato!', 'user' => ['username' => $user['username'], 'email' => $user['email']]]);
    } else {
        // Nuovo utente - registra
        $username = explode('@', $email)[0] . '_' . substr($google_id, -4);
        
        // Verifica se username esiste
        $check_user = $conn->query("SELECT id FROM utenti WHERE username = '$username'");
        if ($check_user->num_rows > 0) {
            $username = $username . rand(100, 999);
        }
        
        $sql = "INSERT INTO utenti (username, email, google_id, foto, created_at, last_login) 
                VALUES ('$username', '$email', '$google_id', '$foto', NOW(), NOW())";
        
        if ($conn->query($sql) === TRUE) {
            $_SESSION['user_id'] = $conn->insert_id;
            $_SESSION['username'] = $username;
            $_SESSION['email'] = $email;
            $_SESSION['foto'] = $foto;
            
            session_write_close();
            
            echo json_encode(['success' => true, 'message' => 'Registrazione completata!', 'user' => ['username' => $username, 'email' => $email]]);
        } else {
            echo json_encode(['success' => false, 'message' => 'Errore durante la registrazione: ' . $conn->error]);
        }
    }
} else {
    echo json_encode(['success' => false, 'message' => 'Metodo non consentito.']);
}

$conn->close();
?>
