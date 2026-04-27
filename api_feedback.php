<?php
header('Content-Type: application/json');
header('Access-Control-Allow-Origin: *');
header('Access-Control-Allow-Methods: POST');

$host = "localhost";
$username = "root";
$password = "";
$dbname = "contatti_db";

// Email amministratore (modifica con la tua email)
$ADMIN_EMAIL = "prezzogiustoits@gmail.com";

$conn = new mysqli($host, $username, $password, $dbname);

if ($conn->connect_error) {
    echo json_encode(['success' => false, 'message' => 'Connessione al database fallita.']);
    exit;
}

if ($_SERVER["REQUEST_METHOD"] == "POST") {
    $data = json_decode(file_get_contents('php://input'), true);
    
    $nome = $conn->real_escape_string($data['nome'] ?? '');
    $email = $conn->real_escape_string($data['email'] ?? '');
    $messaggio = $conn->real_escape_string($data['messaggio'] ?? '');
    
    if (empty($nome) || empty($email) || empty($messaggio)) {
        echo json_encode(['success' => false, 'message' => 'Tutti i campi sono obbligatori.']);
        exit;
    }
    
    if (!filter_var($email, FILTER_VALIDATE_EMAIL)) {
        echo json_encode(['success' => false, 'message' => 'Email non valida.']);
        exit;
    }
    
    // Salva nel database
    $sql = "INSERT INTO messaggi (nome, email, messaggio) VALUES ('$nome', '$email', '$messaggio')";
    $db_success = $conn->query($sql);
    
    // Invia email
    $subject = "Nuovo feedback da PrezzoGiusto - $nome";
    $email_body = "Hai ricevuto un nuovo messaggio dal form di contatto:\n\n";
    $email_body .= "Nome: $nome\n";
    $email_body .= "Email: $email\n";
    $email_body .= "Messaggio:\n$messaggio\n\n";
    $email_body .= "---\nInviato il " . date('d/m/Y H:i:s');
    
    $headers = "From: $email\r\n";
    $headers .= "Reply-To: $email\r\n";
    $headers .= "X-Mailer: PHP/" . phpversion();
    
    $email_sent = mail($ADMIN_EMAIL, $subject, $email_body, $headers);
    
    if ($db_success && $email_sent) {
        echo json_encode(['success' => true, 'message' => 'Messaggio inviato con successo!']);
    } elseif ($db_success) {
        echo json_encode(['success' => true, 'message' => 'Messaggio salvato ma email non inviata.']);
    } else {
        echo json_encode(['success' => false, 'message' => 'Errore durante il salvataggio: ' . $conn->error]);
    }
} else {
    echo json_encode(['success' => false, 'message' => 'Metodo non consentito.']);
}

$conn->close();
?>
