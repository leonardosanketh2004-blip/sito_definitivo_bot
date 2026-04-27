<?php
ini_set('session.cookie_httponly', 1);
ini_set('session.use_only_cookies', 1);
ini_set('session.cookie_samesite', 'Lax');

session_start();

header('Content-Type: application/json');
header('Access-Control-Allow-Origin: *');
header('Access-Control-Allow-Credentials: true');

if (isset($_SESSION['user_id'])) {
    echo json_encode([
        'success' => true, 
        'logged_in' => true, 
        'user' => [
            'id' => $_SESSION['user_id'],
            'username' => $_SESSION['username'],
            'email' => $_SESSION['email'],
            'foto' => $_SESSION['foto'] ?? null
        ]
    ]);
} else {
    echo json_encode(['success' => true, 'logged_in' => false]);
}
?>
