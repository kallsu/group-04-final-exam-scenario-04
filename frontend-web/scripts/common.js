document.body.innerHTML = `
    <header class="site-header">
        <h1>Waste<span>Track</span></h1>
        <h2>IoT Management System</h2>
    </header>

    <div class="app-layout">
        <aside class="sidebar">
            <nav class="nav">
                ${links.map(([href, label]) => `
                    <a href="${href}"
                       class="${active === href ? 'active' : ''}">
                        ${label}
                    </a>
                `).join('')}
            </nav>
        </aside>

        <main class="main">
            ${content}
        </main>
    </div>
`;