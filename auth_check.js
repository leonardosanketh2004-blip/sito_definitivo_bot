// Controlla se l'utente è loggato, altrimenti reindirizza al login
function checkAuth() {
    // Non controllare su login, register, o landing
    const publicPages = ['login.html', 'register.html', 'landing.html'];
    const currentPage = window.location.pathname.split('/').pop();
    
    if (publicPages.includes(currentPage)) return;
    
    // Timeout di sicurezza - nascondi overlay dopo 5 sec max
    const maxWaitTime = 5000;
    let overlayHidden = false;
    
    function hideOverlay() {
        if (overlayHidden) return;
        overlayHidden = true;
        
        const loadingOverlay = document.getElementById('auth-loading');
        if (loadingOverlay) {
            loadingOverlay.style.opacity = '0';
            loadingOverlay.style.transition = 'opacity 0.3s ease';
            setTimeout(() => {
                loadingOverlay.style.display = 'none';
                loadingOverlay.remove();
            }, 300);
        }
    }
    
    setTimeout(() => {
        if (!overlayHidden) {
            console.warn('Auth check timeout - hiding overlay');
            hideOverlay();
        }
    }, maxWaitTime);
    
    fetch('api_check_session.php')
        .then(response => response.json())
        .then(result => {
            if (!result.logged_in) {
                window.location.href = 'login.html';
                return;
            }
            
            console.log('Login OK for user:', result.user.username);
            hideOverlay();
            
            // Mostra info utente nella navbar se presente
            const userNav = document.getElementById('user-nav');
            if (userNav) {
                userNav.innerHTML = `
                    <a href="profilo.html" class="flex items-center gap-2 hover:text-blue-500 transition">
                        <img src="${result.user.foto || 'https://ui-avatars.com/api/?name=' + result.user.username + '&background=3b82f6&color=fff'}" 
                             class="w-8 h-8 rounded-full">
                        <span>${result.user.username}</span>
                    </a>
                `;
            }
            
            // Aggiorna navbar profilo in index.html se esiste
            const navProfile = document.getElementById('nav-profile');
            const navAvatar = document.getElementById('nav-avatar');
            const navUsername = document.getElementById('nav-username');
            
            if (navProfile) navProfile.classList.remove('hidden');
            if (navAvatar) navAvatar.src = result.user.foto || `https://ui-avatars.com/api/?name=${result.user.username}&background=3b82f6&color=fff`;
            if (navUsername) navUsername.textContent = result.user.username;
        })
        .catch(error => {
            console.error('Auth check error:', error);
            
            const loadingOverlay = document.getElementById('auth-loading');
            if (loadingOverlay) {
                loadingOverlay.innerHTML = `
                    <div class="text-center">
                        <div class="w-16 h-16 bg-red-600 rounded-full flex items-center justify-center mx-auto mb-4">
                            <i class="fas fa-exclamation-triangle text-white text-2xl"></i>
                        </div>
                        <p class="text-red-600 dark:text-red-400 font-bold">Errore di connessione</p>
                        <p class="text-gray-500 text-sm mt-2">Ricarica la pagina o accedi di nuovo</p>
                        <button onclick="window.location.href='login.html'" class="mt-4 px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700">
                            Vai al Login
                        </button>
                    </div>
                `;
            }
        });
}

// Esegui immediatamente se DOM pronto, altrimenti attendi
if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', checkAuth);
} else {
    checkAuth();
}
