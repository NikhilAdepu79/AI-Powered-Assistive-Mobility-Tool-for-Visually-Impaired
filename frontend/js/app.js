document.addEventListener('DOMContentLoaded', () => {
    const lightModeBtn = document.getElementById('light-mode');
    const darkModeBtn = document.getElementById('dark-mode');
    const systemModeBtn = document.getElementById('system-mode');
    const authLinksContainer = document.getElementById('auth-links-container');
    const yearSpan = document.getElementById('year');

    // --- THEME LOGIC ---
    const applyTheme = (theme) => {
        if (theme === 'dark') {
            document.documentElement.setAttribute('data-theme', 'dark');
        } else {
            document.documentElement.setAttribute('data-theme', 'light');
        }
    };

    const applySystemTheme = () => {
        // Checks the OS/browser preference for dark mode
        const systemPrefersDark = window.matchMedia('(prefers-color-scheme: dark)').matches;
        applyTheme(systemPrefersDark ? 'dark' : 'light');
    };

    lightModeBtn.addEventListener('click', () => {
        localStorage.setItem('theme', 'light'); // Save user preference
        applyTheme('light');
    });

    darkModeBtn.addEventListener('click', () => {
        localStorage.setItem('theme', 'dark'); // Save user preference
        applyTheme('dark');
    });

    systemModeBtn.addEventListener('click', () => {
        localStorage.removeItem('theme'); // Remove preference to follow system
        applySystemTheme();
    });

    // --- INITIAL THEME LOAD ---
    const savedTheme = localStorage.getItem('theme');
    if (savedTheme) {
        applyTheme(savedTheme); // Apply saved theme if it exists
    } else {
        applySystemTheme(); // Otherwise, default to system preference
    }
    
    // Listen for changes in system preference
    window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', event => {
        if (!localStorage.getItem('theme')) { // Only if user is in "system" mode
            applyTheme(event.matches ? 'dark' : 'light');
        }
    });

    // --- AUTH LOGIC ---
    const isLoggedIn = localStorage.getItem('isLoggedIn') === 'true';
    const userEmail = localStorage.getItem('userEmail');

    if (isLoggedIn && userEmail) {
        authLinksContainer.innerHTML = `
            <span class="nav-link welcome-msg">Welcome, ${userEmail.split('@')[0]}</span>
            <a class="nav-link" href="profile.html">Profile</a>
            <a class="btn" id="logout-btn" href="#">Logout</a>
        `;
        document.getElementById('logout-btn').addEventListener('click', (e) => {
            e.preventDefault();
            localStorage.clear(); // Clear all user data on logout
            window.location.href = 'login.html';
        });
    } else {
        authLinksContainer.innerHTML = `
            <a class="nav-link" href="login.html">Login</a>
            <a class="btn primary" href="signup.html">Sign Up</a>
        `;
    }

    // --- DYNAMIC YEAR IN FOOTER ---
    if (yearSpan) {
        yearSpan.textContent = new Date().getFullYear();
    }
});

