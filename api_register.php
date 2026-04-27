<?php
header('Content-Type: application/json');
header('Access-Control-Allow-Origin: *');
header('Access-Control-Allow-Methods: POST');

session_start();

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
    
    $username = $conn->real_escape_string($data['username'] ?? '');
    $email = $conn->real_escape_string($data['email'] ?? '');
    $password = $data['password'] ?? '';
    
    if (empty($username) || empty($email) || empty($password)) {
        echo json_encode(['success' => false, 'message' => 'Tutti i campi sono obbligatori.']);
        exit;
    }
    
    if (strlen($password) < 6) {
        echo json_encode(['success' => false, 'message' => 'La password deve essere di almeno 6 caratteri.']);
        exit;
    }
    
    // Verifica se username o email esistono già
    $check = $conn->query("SELECT id FROM utenti WHERE username = '$username' OR email = '$email'");
    if ($check->num_rows > 0) {
        echo json_encode(['success' => false, 'message' => 'Username o email già registrati.']);
        exit;
    }
    
    // Hash password
    $password_hash = password_hash($password, PASSWORD_BCRYPT);
    
    $sql = "INSERT INTO utenti (username, email, password_hash, created_at) VALUES ('$username', '$email', '$password_hash', NOW())";
    
    if ($conn->query($sql) === TRUE) {
        $_SESSION['user_id'] = $conn->insert_id;
        $_SESSION['username'] = $username;
        $_SESSION['email'] = $email;
        
        echo json_encode(['success' => true, 'message' => 'Registrazione completata!', 'user' => ['username' => $username, 'email' => $email]]);
    } else {
        echo json_encode(['success' => false, 'message' => 'Errore durante la registrazione: ' . $conn->error]);
    }
} else {
    echo json_encode(['success' => false, 'message' => 'Metodo non consentito.']);
}

$conn->close();
?>
