<?php
// Fix session settings for localhost
ini_set('session.cookie_httponly', 1);
ini_set('session.use_only_cookies', 1);
ini_set('session.cookie_samesite', 'Lax');

session_start();

header('Content-Type: application/json');
header('Access-Control-Allow-Origin: *');
header('Access-Control-Allow-Methods: POST');
header('Access-Control-Allow-Credentials: true');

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
    $password = $data['password'] ?? '';
    
    if (empty($username) || empty($password)) {
        echo json_encode(['success' => false, 'message' => 'Username e password obbligatori.']);
        exit;
    }
    
    $sql = "SELECT id, username, email, password_hash, foto FROM utenti WHERE username = '$username'";
    $result = $conn->query($sql);

    if ($result->num_rows === 1) {
        $user = $result->fetch_assoc();

        if (password_verify($password, $user['password_hash'])) {
            $_SESSION['user_id'] = $user['id'];
            $_SESSION['username'] = $user['username'];
            $_SESSION['email'] = $user['email'];
            $_SESSION['foto'] = $user['foto'];

            // Ensure session is written
            session_write_close();

            echo json_encode(['success' => true, 'message' => 'Login effettuato!', 'user' => ['username' => $user['username'], 'email' => $user['email'], 'foto' => $user['foto']]]);
        } else {
            echo json_encode(['success' => false, 'message' => 'Password errata.']);
        }
    } else {
        echo json_encode(['success' => false, 'message' => 'Utente non trovato.']);
    }
} else {
    echo json_encode(['success' => false, 'message' => 'Metodo non consentito.']);
}

$conn->close();
?>
