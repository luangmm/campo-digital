    document.addEventListener('error', event => {
        const image = event.target;
        if (image instanceof HTMLImageElement && image.hasAttribute('data-fallback-image')) {
            image.removeAttribute('data-fallback-image');
            image.src = '/static/logo_campodigital.jpg';
        }
    }, true);

    let confirmResolve = null;
    let globalProdutores = [];
    let globalNewsArticles = [];
    let expensesChartInstance = null;
    let areaCultureChartInstance = null;
    let monthlyAreaChartInstance = null;
    let adminUsersCache = []; // Cache para usuários na página admin
    let currentPromotionImageBase64 = null; // NOVO: Para armazenar o base64 da imagem da promoção

    // URL base para o backend Flask
    const BASE_URL = '';

    function escapeHtml(value) {
        return String(value ?? '').replace(/[&<>"']/g, character => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
        }[character]));
    }

    function safeUrl(value, fallback) {
        try {
            const url = new URL(value, window.location.origin);
            if (value && ['https:', 'http:'].includes(url.protocol) && !url.username && !url.password) {
                return escapeHtml(url.href);
            }
        } catch {
            // Um endereço inválido recebe o destino padrão.
        }
        return fallback;
    }

    // --- Custom Modal (Alert/Confirm) Functions ---
    function showMessage(title, message) {
        document.getElementById('modalTitle').textContent = title;
        document.getElementById('modalMessage').textContent = message;
        document.getElementById('modalConfirmBtn').textContent = 'OK';
        document.getElementById('modalConfirmBtn').onclick = () => document.getElementById('customModal').classList.add('hidden');
        document.getElementById('modalCancelBtn').classList.add('hidden');
        document.getElementById('customModal').classList.remove('hidden');
    }

    function showConfirm(title, message) {
        return new Promise((resolve) => {
            confirmResolve = resolve;
            document.getElementById('modalTitle').textContent = title;
            document.getElementById('modalMessage').textContent = message;
            document.getElementById('modalConfirmBtn').textContent = 'Sim';
            document.getElementById('modalCancelBtn').textContent = 'Não';
            document.getElementById('modalCancelBtn').classList.remove('hidden');

            document.getElementById('modalConfirmBtn').onclick = () => {
                document.getElementById('customModal').classList.add('hidden');
                confirmResolve(true);
            };
            document.getElementById('modalCancelBtn').onclick = () => {
                document.getElementById('customModal').classList.add('hidden');
                confirmResolve(false);
            };
            document.getElementById('customModal').classList.remove('hidden');
        });
    }

    // --- Authentication & Logout Functions (Moved to top for scope) ---
    function logoutUser() {
        sessionStorage.removeItem('jwt_token');
        sessionStorage.removeItem('user_id');
        sessionStorage.removeItem('user_email');
        sessionStorage.removeItem('user_name');
        sessionStorage.removeItem('is_premium');
        sessionStorage.removeItem('is_admin'); // Limpa o status de admin também
        showMessage('Sessão Encerrada', 'Você saiu da sua conta.');
        renderApp(); // Redireciona para a tela inicial/autenticação
    }

    // --- Utility Functions ---
    function getRandomColors(numColors) {
        const colors = [];
        for (let i = 0; i < numColors; i++) {
            const hue = (i * 137.508) % 360;
            colors.push(`hsl(${hue}, 70%, 50%)`);
        }
        return colors;
    }

    function formatDate(dateString) {
        if (!dateString) return 'Não informada';
        try {
            // Adiciona o fuso horário para garantir a data correta
            const date = new Date(dateString + 'T00:00:00-03:00');
            if (isNaN(date.getTime())) {
                 return 'Data inválida';
            }
            // Formata para o padrão brasileiro sem a hora
            return date.toLocaleDateString('pt-BR', { year: 'numeric', month: 'long', day: 'numeric' });
        } catch (e) {
            console.error("Erro ao formatar data:", e);
            return 'Data inválida';
        }
    }


    // fetchProtected (Moved to top for scope)
    async function fetchProtected(url, options = {}) {
        const token = sessionStorage.getItem('jwt_token');
        const headers = {
            ...options.headers,
            'Content-Type': 'application/json',
        };

        if (token) {
            headers['Authorization'] = `Bearer ${token}`;
        }

        const response = await fetch(url, { ...options, headers });

        if (!response.ok) {
            const errorBody = await response.text();
            try {
                const errorJson = JSON.parse(errorBody);
                if (response.status === 401) {
                    logoutUser(); // Redireciona para login em caso de token expirado/inválido
                    throw new Error('Unauthorized');
                } else if (response.status === 403 && errorJson.error === "Acesso negado. Esta funcionalidade requer uma assinatura Premium.") {
                    showMessage('Acesso Negado', 'Use a conta de demonstração para experimentar este recurso Premium.');
                    showPage('premiumPage');
                    throw new Error('Premium Required');
                } else if (response.status === 403 && errorJson.error === "Acesso negado. Esta funcionalidade é exclusiva para administradores.") {
                    showMessage('Acesso Negado', 'Esta funcionalidade é exclusiva para administradores.');
                    showPage('homePage'); // Redireciona para a home
                    throw new Error('Admin Required');
                }
                throw new Error(errorJson.error || errorJson.message || 'Erro desconhecido do backend');
            } catch (e) {
                if (!(e instanceof SyntaxError)) throw e; // Re-throw para ser capturado acima
                throw new Error(`Erro do backend (não JSON ou parse falhou): ${errorBody || response.statusText}`);
            }
        }
        return response;
    }


    // --- Data Logging Functions ---
    async function logUserActivity(activityType, details = null) {
        const userId = sessionStorage.getItem('user_id');
        if (!userId) {
            console.warn('Não foi possível logar atividade: user_id não encontrado.');
            return;
        }
        try {
            await fetchProtected(`${BASE_URL}/api/log_activity`, {
                method: 'POST',
                body: JSON.stringify({ activity_type: activityType, details: details }),
            });
            console.log(`Atividade logada: ${activityType}`);
        } catch (error) {
            console.error(`Erro ao logar atividade ${activityType}:`, error);
        }
    }

    async function submitAIFeedback(interactionType, rating, comment = null, relatedEntityId = null) {
        const userId = sessionStorage.getItem('user_id');
        if (!userId) {
            console.warn('Não foi possível enviar feedback: user_id não encontrado.');
            return;
        }
        try {
            const response = await fetchProtected(`${BASE_URL}/api/ai_feedback`, {
                method: 'POST',
                body: JSON.stringify({
                    interaction_type: interactionType,
                    rating: rating,
                    comment: comment,
                    related_entity_id: relatedEntityId
                }),
            });
            if (response.ok) {
                console.log(`Feedback da IA enviado para ${interactionType} com rating ${rating}`);
                // showMessage('Feedback Enviado', 'Obrigado pelo seu feedback!'); // Avoid too many popups
            } else {
                const errorData = await response.json();
                console.error('Erro ao enviar feedback da IA:', errorData);
                showMessage('Erro no Feedback', `Não foi possível enviar o feedback: ${errorData.error || 'Erro desconhecido'}`);
            }
        } catch (error) {
            console.error(`Erro de conexão ao enviar feedback da IA ${interactionType}:`, error);
            showMessage('Erro de Conexão', 'Erro de conexão ao enviar feedback. Tente novamente.');
        }
    }

    // --- Form Reset Functions ---
    function resetProdutorForm() {
        document.getElementById('produtorForm').reset();
        document.getElementById('produtorIdToEdit').value = '';
        document.getElementById('submitProdutorBtn').textContent = 'Salvar Perfil';
        document.getElementById('produtorMessage').textContent = '';
        document.getElementById('produtorRegion').value = '';
        document.getElementById('produtorPropertyType').value = '';
        document.getElementById('produtorMainCulture').value = '';
    }

    function resetDespesaForm() {
        document.getElementById('despesaForm').reset();
        document.getElementById('despesaIdToEdit').value = '';
        document.getElementById('despesaFormTitle').textContent = 'Adicionar Nova Despesa';
        document.getElementById('submitDespesaBtn').textContent = 'Registrar Despesa';
        document.getElementById('despesaMessage').textContent = '';
        document.getElementById('despesaProdutorSelect').innerHTML = '';
        populateProdutorDropdownsForForms();
    }

    function resetEstoqueForm() {
        document.getElementById('estoqueForm').reset();
        document.getElementById('estoqueIdToEdit').value = '';
        document.getElementById('estoqueFormTitle').textContent = 'Adicionar Novo Item de Estoque';
        document.getElementById('submitEstoqueBtn').textContent = 'Adicionar Item ao Estoque';
        document.getElementById('estoqueMessage').textContent = '';
        document.getElementById('estoqueProdutorSelect').innerHTML = '';
        populateProdutorDropdownsForForms();
    }

    function resetPlantioForm() {
        document.getElementById('plantioForm').reset();
        document.getElementById('plantioIdToEdit').value = '';
        document.getElementById('plantioFormTitle').textContent = 'Registrar Novo Plantio';
        document.getElementById('submitPlantioBtn').textContent = 'Registrar Plantio';
        document.getElementById('plantioMessage').textContent = '';
        document.getElementById('plantioStatus').value = 'Em Andamento';
        document.getElementById('plantioProdutorSelect').innerHTML = '';
        populateProdutorDropdownsForForms();
    }

    // --- Dropdown Population Function (now only for forms, for current user's producer) ---
    async function populateProdutorDropdownsForForms() {
        const despesaSelect = document.getElementById('despesaProdutorSelect');
        const estoqueSelect = document.getElementById('estoqueProdutorSelect');
        const plantioSelect = document.getElementById('plantioProdutorSelect');
        const isAdmin = sessionStorage.getItem('is_admin') === 'true';

        // Clear current options
        despesaSelect.innerHTML = '';
        estoqueSelect.innerHTML = '';
        plantioSelect.innerHTML = '';

        // Handle loading state
        const loadingOption = '<option value="">Carregando...</option>';
        despesaSelect.innerHTML = loadingOption;
        estoqueSelect.innerHTML = loadingOption;
        plantioSelect.innerHTML = loadingOption;

        try {
            const response = await fetchProtected(`${BASE_URL}/api/produtores`);
            const producersToLoad = await response.json();
            globalProdutores = producersToLoad;

            // Reset options before adding new ones
            despesaSelect.innerHTML = '<option value="">-- Selecione --</option>';
            estoqueSelect.innerHTML = '<option value="">-- Selecione --</option>';
            plantioSelect.innerHTML = '<option value="">-- Selecione --</option>';

            if (producersToLoad.length > 0) {
                producersToLoad.forEach(produtor => {
                    const option = document.createElement('option');
                    option.value = produtor.id;
                    option.textContent = produtor.nome;
                    despesaSelect.appendChild(option.cloneNode(true));
                    estoqueSelect.appendChild(option.cloneNode(true));
                    plantioSelect.appendChild(option.cloneNode(true));
                });

                if (!isAdmin && producersToLoad.length === 1) {
                    despesaSelect.value = producersToLoad[0].id;
                    despesaSelect.disabled = true;
                    estoqueSelect.value = producersToLoad[0].id;
                    estoqueSelect.disabled = true;
                    plantioSelect.value = producersToLoad[0].id;
                    plantioSelect.disabled = true;
                } else {
                    despesaSelect.disabled = false;
                    estoqueSelect.disabled = false;
                    plantioSelect.disabled = false;
                }
            } else {
                const noProdOption = '<option value="" disabled>Nenhum perfil cadastrado.</option>';
                despesaSelect.innerHTML = noProdOption;
                estoqueSelect.innerHTML = noProdOption;
                plantioSelect.innerHTML = noProdOption;
            }
        } catch (error) {
            console.error('Erro ao carregar produtores para dropdowns:', error);
            const errorOption = '<option value="">Erro ao carregar.</option>';
            if (error.message !== 'Unauthorized' && error.message !== 'Premium Required' && error.message !== 'Admin Required') {
                despesaSelect.innerHTML = errorOption;
                estoqueSelect.innerHTML = errorOption;
                plantioSelect.innerHTML = errorOption;
            }
        }
    }


    // SUBSTITUA PELA NOVA VERSÃO CORRIGIDA
    async function showPage(pageId) {
        const authScreen = document.getElementById('authScreen');
        const dashboardContent = document.getElementById('dashboardContent');
        const splashScreen = document.getElementById('splashScreen');
        const sidebar = document.getElementById('sidebar');
        const isPremium = sessionStorage.getItem('is_premium') === 'true';
        const isAdmin = sessionStorage.getItem('is_admin') === 'true';

        authScreen.classList.add('hidden');
        dashboardContent.classList.add('hidden');
        splashScreen.classList.add('hidden');

        const pages = document.querySelectorAll('.page-content');
        pages.forEach(page => page.classList.add('hidden'));

        const premiumFeaturesPages = ['metricsPage', 'soil-analysisPage', 'newsPage'];
        if (premiumFeaturesPages.includes(pageId) && !isPremium) {
            showMessage('Acesso Negado', 'Use a conta de demonstração para experimentar este recurso Premium.');
            pageId = 'premiumPage';
        }

        if (pageId === 'adminPage' && !isAdmin) {
             showMessage('Acesso Negado', 'Esta funcionalidade é exclusiva para administradores.');
             pageId = 'homePage';
        }

        if (pageId === 'authScreen') {
            authScreen.classList.remove('hidden');
        } else if (pageId === 'splashScreen') {
            splashScreen.classList.remove('hidden');
        } else {
            dashboardContent.classList.remove('hidden');
            document.getElementById(pageId).classList.remove('hidden');
            sidebar.classList.remove('hidden');
        }

        const navLinks = document.querySelectorAll('.sidebar-nav a');
        navLinks.forEach(link => link.classList.remove('active'));
        const pageName = pageId.replace('Page', '').replace('produtores', 'profile');
        const activeLink = document.querySelector(`.sidebar-nav a[data-page="${pageName}"]`);
        if (activeLink) activeLink.classList.add('active');

        if (sessionStorage.getItem('jwt_token')) {
            logUserActivity('view_page', `Página: ${pageId}`);
        }

        // ==================================================================
        // NOVO BLOCO: Garante que os produtores são carregados nos formulários
        // ANTES de qualquer outra coisa na página.
        // ==================================================================
        const formPages = ['despesasPage', 'estoquePage', 'plantioPage'];
        if (formPages.includes(pageId)) {
            populateProdutorDropdownsForForms();
        }
        // ==================================================================

        if (pageId === 'profilePage') await loadAndDisplayProducerProfile();
        if (pageId === 'despesasPage') document.getElementById('loadDespesas').click();
        if (pageId === 'estoquePage') document.getElementById('loadEstoque').click();
        if (pageId === 'plantioPage') document.getElementById('loadPlantios').click();
        if (pageId === 'metricsPage') loadMetricsPageData();
        if (pageId === 'newsPage') displayNewsArticles();
        if (pageId === 'adminPage') loadAdminDashboard();
        if (pageId === 'promotionsPage') loadPromotions();

        updatePremiumFeaturesVisibility(isPremium);
        updateAdminFeaturesVisibility(isAdmin);
    }

    // --- Authentication Flow (Email/Password) ---
    function showLoginForm() {
        document.getElementById('loginFormContainer').classList.remove('hidden');
        document.getElementById('registerFormContainer').classList.add('hidden');
        document.getElementById('loginMessage').textContent = '';
        document.getElementById('registerMessage').textContent = '';
    }

    function showRegisterForm() {
        document.getElementById('loginFormContainer').classList.add('hidden');
        document.getElementById('registerFormContainer').classList.remove('hidden');
        document.getElementById('loginMessage').textContent = '';
        document.getElementById('registerMessage').textContent = '';
    }

    // Main render function
    async function renderApp() {
        const token = sessionStorage.getItem('jwt_token');
        const sidebar = document.getElementById('sidebar');
        const contactBtn = document.getElementById('contactUsBtn');
        const splashScreen = document.getElementById('splashScreen');
        const authScreen = document.getElementById('authScreen');
        const dashboardContent = document.getElementById('dashboardContent');
        const body = document.body;

        const isPremium = sessionStorage.getItem('is_premium') === 'true';
        const isAdmin = sessionStorage.getItem('is_admin') === 'true';

        sidebar.classList.add('hidden');
        contactBtn.classList.add('hidden');
        splashScreen.classList.add('hidden');
        authScreen.classList.add('hidden');
        dashboardContent.classList.add('hidden');
        body.classList.remove('flex');
        splashScreen.classList.remove('full-page');

        if (token) {
            body.classList.add('flex');
            sidebar.classList.remove('hidden');
            contactBtn.classList.remove('hidden');
            dashboardContent.classList.remove('hidden');

            document.getElementById('loggedInUserName').textContent = sessionStorage.getItem('user_name') || 'Agricultor';

            updatePremiumFeaturesVisibility(isPremium);
            updateAdminFeaturesVisibility(isAdmin);
            updatePremiumSidebarLink();

            await checkAndShowProducerProfileForm();
            loadDashboardSummary();
            logUserActivity('view_dashboard_initial', 'Usuário logado e visualizando o dashboard.');
        } else {
            splashScreen.classList.remove('hidden');
            splashScreen.classList.add('full-page');
        }
    }

    // Function to check if user has a producer profile and redirect if not
    async function checkAndShowProducerProfileForm() {
        const isAdmin = sessionStorage.getItem('is_admin') === 'true';
        if (isAdmin) {
            showPage('homePage');
            return;
        }

        try {
            const response = await fetchProtected(`${BASE_URL}/api/user/has_producer`);
            const data = await response.json();
            if (!data.has_producer) {
                showMessage('Cadastro Necessário', 'Por favor, complete seu perfil de produtor para começar a usar o aplicativo. Esta é uma etapa única!');
                document.getElementById('profileCreationMessage').classList.remove('hidden');
                showPage('profilePage');
            } else {
                document.getElementById('profileCreationMessage').classList.add('hidden');

                showPage('homePage');
            }
        } catch (error) {
            console.error('Erro ao verificar perfil do produtor:', error);
            showMessage('Erro', 'Não foi possível verificar seu perfil de produtor. Tente novamente mais tarde.');
            showPage('homePage');
        }
    }


    // Função para atualizar a visibilidade dos links premium na sidebar
    function updatePremiumFeaturesVisibility(isPremium) {
        const premiumButtons = document.querySelectorAll('#homePage .premium-feature-button');
        premiumButtons.forEach(button => {
            button.disabled = !isPremium;
            if (isPremium) {
                button.classList.remove('opacity-50', 'pointer-events-none');
            } else {
                button.classList.add('opacity-50', 'pointer-events-none');
            }
        });
    }

    // SUBSTITUA PELA NOVA FUNÇÃO ABAIXO
    function updateAdminFeaturesVisibility(isAdmin) {
        const adminLink = document.getElementById('adminLink');
        if (adminLink) {
            // Esta é a mudança principal:
            // Se for admin, o botão fica visível (display: flex).
            // Se NÃO for admin, o botão desaparece (display: none).
            // Isso sobrescreve qualquer regra de CSS.
            adminLink.style.display = isAdmin ? 'flex' : 'none';
        }

        // A lógica para a outra seção continua a mesma e separada.
        const adminStatusSection = document.getElementById('backendStatusSection');
        if (adminStatusSection) {
            adminStatusSection.classList.toggle('hidden', !isAdmin);
        }
    }

    // Função para atualizar o link "Assinar Premium" na sidebar
    function updatePremiumSidebarLink() {
        const premiumLink = document.getElementById('premiumLink');
        const isPremium = sessionStorage.getItem('is_premium') === 'true';
        if (premiumLink) {
            premiumLink.classList.toggle('hidden', isPremium);
        }
    }

    // --- Specific Load Functions ---
    async function loadDashboardSummary() {
        try {
            const response = await fetchProtected(`${BASE_URL}/api/dashboard/summary`);
            const summary = await response.json();
            document.getElementById('summaryProdutores').textContent = summary.total_produtores;
            document.getElementById('summaryDespesas').textContent = `R$ ${summary.total_despesas.toFixed(2).replace('.', ',')}`;
            document.getElementById('summaryEstoque').textContent = summary.total_itens_estoque;
            document.getElementById('summaryPlantios').textContent = summary.total_plantios;
            document.getElementById('summaryAreaPlantada').textContent = `${summary.total_area_plantada.toFixed(2).replace('.', ',')} ha`;
        } catch (error) {
            console.error('Erro ao carregar resumo do dashboard:', error);
            if (error.message !== 'Unauthorized' && error.message !== 'Premium Required' && error.message !== 'Admin Required') {
                document.getElementById('summaryProdutores').textContent = 'Erro';
                document.getElementById('summaryDespesas').textContent = 'Erro';
                document.getElementById('summaryEstoque').textContent = 'Erro';
                document.getElementById('summaryPlantios').textContent = 'Erro';
                document.getElementById('summaryAreaPlantada').textContent = 'Erro';
            }
        }
    }

    // Nova função para carregar dados da página de Métricas (apenas gráficos)
    async function loadMetricsPageData() {
        logUserActivity('load_metrics_page', 'Carregando métricas de uso e IA (apenas gráficos).');
        document.getElementById('loadDespesas').click();
        document.getElementById('loadPlantios').click();
    }


    // --- CRUD Operations for Produtores (now "My Profile" for users, "All Producers" for admin) ---
    async function loadAndDisplayProducerProfile() {
        const isAdmin = sessionStorage.getItem('is_admin') === 'true';
        const producerEmailInput = document.getElementById('produtorEmail');
        producerEmailInput.value = sessionStorage.getItem('user_email') || '';
        document.getElementById('produtorIdToEdit').value = '';

        if (isAdmin) {
            document.getElementById('profilePageTitle').textContent = 'Gerenciar Perfis de Produtor';
            document.getElementById('submitProdutorBtn').textContent = 'Adicionar Novo Produtor (Admin)';
            document.getElementById('allProdutoresAdminSection').classList.remove('hidden');
            resetProdutorForm();
            await loadAllProdutoresForAdminTable();
            return;
        }

        document.getElementById('profilePageTitle').textContent = 'Meu Perfil de Produtor';
        document.getElementById('submitProdutorBtn').textContent = 'Salvar Perfil';
        document.getElementById('allProdutoresAdminSection').classList.add('hidden');

        try {
            const response = await fetchProtected(`${BASE_URL}/api/produtores`);
            const producers = await response.json();

            if (producers.length > 0) {
                const produtor = producers[0];
                document.getElementById('produtorIdToEdit').value = produtor.id;
                document.getElementById('produtorNome').value = produtor.nome;
                document.getElementById('produtorEmail').value = produtor.email || sessionStorage.getItem('user_email');
                document.getElementById('produtorTelefone').value = produtor.telefone || '';
                document.getElementById('produtorPropriedade').value = produtor.propriedade || '';
                document.getElementById('produtorRegion').value = produtor.region || '';
                document.getElementById('produtorPropertyType').value = produtor.property_type || '';
                document.getElementById('produtorMainCulture').value = produtor.main_culture || '';
                document.getElementById('profileCreationMessage').classList.add('hidden');
                logUserActivity('view_producer_profile', 'Perfil de produtor visualizado/editado.');

            } else {
                resetProdutorForm();
                document.getElementById('profileCreationMessage').classList.remove('hidden');
                logUserActivity('no_producer_profile', 'Usuário sem perfil de produtor, exibindo formulário de criação.');
            }
        } catch (error) {
            console.error('Erro ao carregar perfil do produtor:', error);
            if (error.message !== 'Unauthorized') {
                showMessage('Erro', `Não foi possível carregar seu perfil de produtor: ${error.message}.`);
            }
            resetProdutorForm();
            document.getElementById('profileCreationMessage').classList.remove('hidden');
        }
    }


    async function submitProducerForm() {
        const id = document.getElementById('produtorIdToEdit').value;
        const method = id ? 'PUT' : 'POST';
        const url = id ? `${BASE_URL}/api/produtores/${id}` : `${BASE_URL}/api/produtores`;

        const payload = {
            nome: document.getElementById('produtorNome').value,
            telefone: document.getElementById('produtorTelefone').value,
            propriedade: document.getElementById('produtorPropriedade').value,
            region: document.getElementById('produtorRegion').value,
            property_type: document.getElementById('produtorPropertyType').value,
            main_culture: document.getElementById('produtorMainCulture').value
        };

        const messageElement = document.getElementById('produtorMessage');
        messageElement.textContent = 'A processar...';
        try {
            const response = await fetchProtected(url, { method: method, body: JSON.stringify(payload) });
            const data = await response.json();
            if (response.ok) {
                showMessage('Sucesso', data.message);
                resetProdutorForm();
                logUserActivity(id ? 'update_produtor_profile' : 'add_produtor_profile', `Perfil produtor ${payload.nome} ${id ? 'atualizado' : 'adicionado'}.`);
                loadDashboardSummary();

                const isAdmin = sessionStorage.getItem('is_admin') === 'true';
                if (!isAdmin) {
                    await checkAndShowProducerProfileForm();
                } else {
                    await loadAllProdutoresForAdminTable();
                }

            } else {
                showMessage('Erro', `Erro ao ${id ? 'atualizar' : 'adicionar'} perfil de produtor: ${data.error || 'Erro desconhecido'}`);
            }
        } catch (error) {
            console.error('Erro ao enviar formulário de produtor:', error);
            showMessage('Erro de Conexão', `Erro ao ${id ? 'atualizar' : 'adicionar'} perfil de produtor.`);
        }
    }


    async function loadAllProdutoresForAdminTable() {
        const produtoresListAdminDiv = document.getElementById('produtoresListAdmin');
        produtoresListAdminDiv.innerHTML = '<p class="text-cinza-escuro">Carregando todos os produtores...</p>';
        logUserActivity('admin_load_all_produtores', 'Admin carregando todos os produtores.');

        try {
            const response = await fetchProtected(`${BASE_URL}/api/produtores`);
            const produtores = await response.json();

            if (produtores.length > 0) {
                produtoresListAdminDiv.innerHTML = '';
                produtores.forEach(produtor => {
                    const produtorCard = document.createElement('div');
                    produtorCard.className = 'bg-branco p-4 rounded-lg shadow-md border-l-4 border-verde-escuro flex flex-col sm:flex-row justify-between items-start sm:items-center mb-2';
                    produtorCard.innerHTML = `
                        <div class="flex-grow mb-2 sm:mb-0">
                            <p class="font-bold text-verde-escuro text-lg">${escapeHtml(produtor.nome)}</p>
                            <p class="text-sm text-cinza-escuro">ID: ${escapeHtml(produtor.id)} | Email: ${escapeHtml(produtor.email)}</p>
                            <p class="text-sm text-cinza-escuro">Usuário App ID: ${escapeHtml(produtor.user_id)}</p>
                            <p class="text-sm text-cinza-escuro">Telefone: ${escapeHtml(produtor.telefone || 'Não informado')} | Propriedade: ${escapeHtml(produtor.propriedade || 'Não informada')}</p>
                            <p class="text-sm text-cinza-escuro">Região: ${escapeHtml(produtor.region || 'Não informada')} | Tipo: ${escapeHtml(produtor.property_type || 'Não informado')} | Cultura Principal: ${escapeHtml(produtor.main_culture || 'Não informada')}</p>
                            <p class="text-xs text-cinza-claro mt-1">Registrado em: ${escapeHtml(formatDate(produtor.data_cadastro))}</p>
                        </div>
                        <div class="flex flex-col sm:flex-row space-y-2 sm:space-y-0 sm:space-x-2 w-full sm:w-auto mt-2 sm:mt-0">
                            <button data-id="${escapeHtml(produtor.id)}" data-action="edit-any-produtor" class="btn-secondary">Editar</button>
                            <button data-id="${escapeHtml(produtor.id)}" data-action="delete-any-produtor" class="btn-danger">Excluir</button>
                        </div>
                    `;
                    produtoresListAdminDiv.appendChild(produtorCard);
                });
            } else {
                produtoresListAdminDiv.innerHTML = '<p class="text-cinza-escuro">Nenhum produtor registrado no sistema.</p>';
            }
        } catch (error) {
            console.error('Erro ao carregar todos os produtores para admin:', error);
            produtoresListAdminDiv.innerHTML = `<p class="text-red-soft">Erro ao carregar produtores: ${escapeHtml(error.message)}.</p>`;
        }
    }

    async function editAnyProdutorAsAdmin(id) {
        try {
            const response = await fetchProtected(`${BASE_URL}/api/produtores/${id}`);
            const produtor = await response.json();
            document.getElementById('produtorIdToEdit').value = produtor.id;
            document.getElementById('produtorNome').value = produtor.nome;
            document.getElementById('produtorEmail').value = produtor.email || '';
            document.getElementById('produtorTelefone').value = produtor.telefone || '';
            document.getElementById('produtorPropriedade').value = produtor.propriedade || '';
            document.getElementById('produtorRegion').value = produtor.region || '';
            document.getElementById('produtorPropertyType').value = produtor.property_type || '';
            document.getElementById('produtorMainCulture').value = produtor.main_culture || '';

            document.getElementById('profilePageTitle').textContent = 'Editar Produtor (Admin)';
            document.getElementById('submitProdutorBtn').textContent = 'Atualizar Produtor (Admin)';
            logUserActivity('admin_edit_produtor_form', `Admin editando produtor ID: ${id}`);
        } catch (error) {
            console.error('Erro ao carregar produtor para edição (Admin):', error);
            showMessage('Erro', `Não foi possível carregar os dados do produtor para edição: ${error.message}.`);
        }
    }

    async function deleteAnyProdutorAsAdmin(id) {
        const confirmation = await showConfirm('Confirmar Exclusão (Admin)', 'Tem certeza que deseja excluir este produtor e todos os seus dados associados (despesas, estoque, plantios)? Esta ação é irreversível.');
        if (!confirmation) return;

        try {
            const response = await fetchProtected(`${BASE_URL}/api/produtores/${id}`, { method: 'DELETE' });
            const data = await response.json();
            if (response.ok) {
                showMessage('Sucesso', data.message);
                await loadAllProdutoresForAdminTable();
                logUserActivity('admin_delete_produtor', `Admin excluiu produtor ID: ${id}.`);
                loadDashboardSummary();
            } else {
                showMessage('Erro', `Erro ao excluir produtor (Admin): ${data.error || 'Erro desconhecido'}`);
            }
        } catch (error) {
            console.error('Erro ao excluir produtor (Admin):', error);
            showMessage('Erro de Conexão', `Erro ao excluir produtor (Admin).`);
        }
    }


    // --- CRUD Operations for Despesas ---
    async function editDespesa(id) {
        try {
            const response = await fetchProtected(`${BASE_URL}/api/despesas/${id}`);
            const despesa = await response.json();
            document.getElementById('despesaIdToEdit').value = despesa.id;
            document.getElementById('despesaDescricao').value = despesa.descricao;
            document.getElementById('despesaValor').value = despesa.valor;
            const produtorSelect = document.getElementById('despesaProdutorSelect');
            produtorSelect.value = despesa.produtor_id;
            produtorSelect.disabled = sessionStorage.getItem('is_admin') !== 'true';
            document.getElementById('despesaCategoria').value = despesa.categoria || '';

            document.getElementById('despesaFormTitle').textContent = 'Editar Despesa';
            document.getElementById('submitDespesaBtn').textContent = 'Atualizar Despesa';
            logUserActivity('edit_despesa_form', `Editando despesa ID: ${id}`);
        } catch (error) {
            console.error('Erro ao carregar despesa para edição:', error);
            if (error.message !== 'Unauthorized' && error.message !== 'Premium Required') {
                showMessage('Erro', `Não foi possível carregar os dados da despesa para edição: ${error.message}.`);
            }
        }
    }

    async function deleteDespesa(id) {
        const confirmation = await showConfirm('Confirmar Exclusão', 'Tem certeza que deseja excluir esta despesa?');
        if (!confirmation) return;

        try {
            const response = await fetchProtected(`${BASE_URL}/api/despesas/${id}`, { method: 'DELETE' });
            const data = await response.json();
            if (response.ok) {
                showMessage('Sucesso', data.message);
                document.getElementById('loadDespesas').click();
                logUserActivity('delete_despesa', `Despesa ID: ${id} excluída.`);
                loadDashboardSummary();
            } else {
                showMessage('Erro', `Erro ao excluir despesa: ${data.error || 'Erro desconhecido'}`);
            }
        } catch (error) {
            console.error('Erro ao excluir despesa:', error);
            showMessage('Erro de Conexão', `Erro ao excluir despesa.`);
        }
    }

    // --- CRUD Operations for Estoque ---
    async function editEstoque(id) {
        try {
            const response = await fetchProtected(`${BASE_URL}/api/estoque/${id}`);
            const item = await response.json();
            document.getElementById('estoqueIdToEdit').value = item.id;
            document.getElementById('estoqueItem').value = item.item;
            document.getElementById('estoqueQuantidade').value = item.quantidade;
            document.getElementById('estoqueUnidade').value = item.unidade || '';
            const produtorSelect = document.getElementById('estoqueProdutorSelect');
            produtorSelect.value = item.produtor_id;
            produtorSelect.disabled = sessionStorage.getItem('is_admin') !== 'true';
            document.getElementById('estoqueLocalizacao').value = item.localizacao || '';

            document.getElementById('estoqueFormTitle').textContent = 'Editar Item de Estoque';
            document.getElementById('submitEstoqueBtn').textContent = 'Atualizar Item';
            logUserActivity('edit_estoque_form', `Editando item de estoque ID: ${id}`);
        } catch (error) {
            console.error('Erro ao carregar item de estoque para edição:', error);
            if (error.message !== 'Unauthorized' && error.message !== 'Premium Required') {
                showMessage('Erro', `Não foi possível carregar os dados do item de estoque para edição: ${error.message}.`);
            }
        }
    }

    async function deleteEstoque(id) {
        const confirmation = await showConfirm('Confirmar Exclusão', 'Tem certeza que deseja excluir este item do estoque?');
        if (!confirmation) return;

        try {
            const response = await fetchProtected(`${BASE_URL}/api/estoque/${id}`, { method: 'DELETE' });
            const data = await response.json();
            if (response.ok) {
                showMessage('Sucesso', data.message);
                document.getElementById('loadEstoque').click();
                logUserActivity('delete_estoque', `Item de estoque ID: ${id} excluído.`);
                loadDashboardSummary();
            } else {
                showMessage('Erro', `Erro ao excluir item de estoque: ${data.error || 'Erro desconhecido'}`);
            }
        } catch (error) {
            console.error('Erro ao excluir item de estoque:', error);
            showMessage('Erro de Conexão', `Erro ao excluir item de estoque.`);
        }
    }

    // --- CRUD Operations for Plantio ---
    async function editPlantio(id) {
        try {
            const response = await fetchProtected(`${BASE_URL}/api/plantios/${id}`);
            const plantio = await response.json();
            document.getElementById('plantioIdToEdit').value = plantio.id;
            document.getElementById('plantioCultura').value = plantio.cultura;
            document.getElementById('plantioArea').value = plantio.area_ha;
            document.getElementById('plantioDataPlantio').value = plantio.data_plantio ? new Date(plantio.data_plantio  + 'T00:00:00-03:00').toISOString().split('T')[0] : '';
            document.getElementById('plantioDataColheitaPrevista').value = plantio.data_colheita_prevista ? new Date(plantio.data_colheita_prevista + 'T00:00:00-03:00').toISOString().split('T')[0] : '';
            document.getElementById('plantioStatus').value = plantio.status;
            document.getElementById('plantioObservacoes').value = plantio.observacoes || '';
            const produtorSelect = document.getElementById('plantioProdutorSelect');
            produtorSelect.value = plantio.produtor_id;
            produtorSelect.disabled = sessionStorage.getItem('is_admin') !== 'true';

            document.getElementById('plantioFormTitle').textContent = 'Editar Registro de Plantio';
            document.getElementById('submitPlantioBtn').textContent = 'Atualizar Plantio';
            logUserActivity('edit_plantio_form', `Editando plantio ID: ${id}`);
        } catch (error) {
            console.error('Erro ao carregar plantio para edição:', error);
            if (error.message !== 'Unauthorized' && error.message !== 'Premium Required') {
                showMessage('Erro', `Não foi possível carregar os dados do plantio para edição: ${error.message}.`);
            }
        }
    }

    async function deletePlantio(id) {
        const confirmation = await showConfirm('Confirmar Exclusão', 'Tem certeza que deseja excluir este registro de plantio?');
        if (!confirmation) return;

        try {
            const response = await fetchProtected(`${BASE_URL}/api/plantios/${id}`, { method: 'DELETE' });
            const data = await response.json();
            if (response.ok) {
                showMessage('Sucesso', data.message);
                document.getElementById('loadPlantios').click();
                logUserActivity('delete_plantio', `Plantio ID: ${id} excluído.`);
                loadDashboardSummary();
            } else {
                showMessage('Erro', `Erro ao excluir plantio: ${data.error || 'Erro desconhecido'}`);
            }
        } catch (error) {
            console.error('Erro ao excluir plantio:', error);
            showMessage('Erro de Conexão', `Erro ao excluir plantio.`);
        }
    }

    // COLE ESTE BLOCO DE FUNÇÕES JUNTO COM AS OUTRAS (DEPOIS DE deletePlantio)

    // --- CRUD Operations for Animais ---
    function resetAnimalForm() {
        document.getElementById('animalForm').reset();
        document.getElementById('animalIdToEdit').value = '';
        document.getElementById('animalFormTitle').textContent = 'Adicionar Novo Animal';
        document.getElementById('submitAnimalBtn').textContent = 'Registrar Animal';
        document.getElementById('animalMessage').textContent = '';
        document.getElementById('animalStatus').value = 'Ativo';
    }

    async function loadAnimais() {
        const animaisListDiv = document.getElementById('animaisList');
        animaisListDiv.innerHTML = '<p class="text-cinza-escuro">Carregando rebanho...</p>';

        try {
            const response = await fetchProtected(`${BASE_URL}/api/animais`);
            const animais = await response.json();

            if (animais.length > 0) {
                animaisListDiv.innerHTML = '';
                animais.forEach(animal => {
                    const animalCard = document.createElement('div');
                    animalCard.className = 'bg-branco p-4 rounded-lg shadow-md border-l-4 border-laranja flex flex-col sm:flex-row justify-between items-start sm:items-center';
                    animalCard.innerHTML = `
                        <div class="flex-grow mb-2 sm:mb-0">
                            <p class="font-bold text-laranja text-lg">${escapeHtml(animal.identificacao)}</p>
                            <p class="text-sm text-cinza-escuro">Espécie: ${escapeHtml(animal.especie)} | Raça: ${escapeHtml(animal.raca || 'N/A')}</p>
                            <p class="text-sm text-cinza-escuro">Sexo: ${escapeHtml(animal.sexo || 'N/A')} | Status: ${escapeHtml(animal.status)}</p>
                            <p class="text-xs text-cinza-escuro mt-1">Nascimento: ${escapeHtml(formatDate(animal.data_nascimento))}</p>
                        </div>
                        <div class="flex flex-col sm:flex-row space-y-2 sm:space-y-0 sm:space-x-2 w-full sm:w-auto mt-2 sm:mt-0">
                            <button data-id="${escapeHtml(animal.id)}" data-action="edit-animal" class="btn-secondary">Editar</button>
                            <button data-id="${escapeHtml(animal.id)}" data-action="delete-animal" class="btn-danger">Excluir</button>
                        </div>
                    `;
                    animaisListDiv.appendChild(animalCard);
                });
            } else {
                animaisListDiv.innerHTML = '<p class="text-cinza-escuro">Nenhum animal registrado no seu rebanho.</p>';
            }
        } catch (error) {
            console.error('Erro ao carregar animais:', error);
            if (error.message !== 'Unauthorized') {
                 animaisListDiv.innerHTML = `<p class="text-red-soft">Erro ao carregar o rebanho: ${escapeHtml(error.message)}.</p>`;
            }
        }
    }

    async function editAnimal(id) {
        try {
            document.getElementById('animalIdToEdit').value = id;
            document.getElementById('animalFormTitle').textContent = 'Editar Animal';
            document.getElementById('submitAnimalBtn').textContent = 'Atualizar Animal';

            logUserActivity('edit_animal_form', `Preparando para editar animal ID: ${id}`);
            document.getElementById('animalForm').scrollIntoView({ behavior: 'smooth' });
            showMessage("Atenção", "Preencha o formulário para atualizar os dados do animal. Para sua segurança, os dados antigos não são recarregados no formulário.");

        } catch (error) {
            console.error('Erro ao preparar edição do animal:', error);
            showMessage('Erro', `Não foi possível preparar a edição: ${error.message}.`);
        }
    }

    async function deleteAnimal(id) {
        const confirmation = await showConfirm('Confirmar Exclusão', 'Tem certeza que deseja excluir este animal do rebanho?');
        if (!confirmation) return;

        try {
            const response = await fetchProtected(`${BASE_URL}/api/animais/${id}`, { method: 'DELETE' });
            const data = await response.json();
            if (response.ok) {
                showMessage('Sucesso', data.message);
                document.getElementById('loadAnimais').click();
                logUserActivity('delete_animal', `Animal ID: ${id} excluído.`);
            } else {
                showMessage('Erro', `Erro ao excluir animal: ${data.error || 'Erro desconhecido'}`);
            }
        } catch (error) {
            console.error('Erro ao excluir animal:', error);
            showMessage('Erro de Conexão', `Erro ao excluir animal.`);
        }
    }

    // --- News Functions ---
    async function displayNewsArticles() {
        const newsListDiv = document.getElementById('newsList');
        newsListDiv.innerHTML = '<p class="text-cinza-escuro" id="newsLoadingMessage">Carregando notícias salvas...</p>';
        try {
            const response = await fetchProtected(`${BASE_URL}/api/news-articles`);
            globalNewsArticles = await response.json();

            if (globalNewsArticles.length > 0) {
                newsListDiv.innerHTML = '';
                globalNewsArticles.forEach(article => {
                    const articleCard = document.createElement('div');
                    articleCard.className = 'bg-branco p-4 rounded-lg shadow-md border-l-4 border-verde-escuro flex flex-col space-y-2';
                    articleCard.innerHTML = `
                        <h3 class="font-bold text-verde-escuro text-xl">${escapeHtml(article.title)}</h3>
                        <p class="text-sm text-cinza-escuro line-clamp-3">${escapeHtml(article.content)}</p>
                        <p class="text-xs text-cinza-claro">Publicado em: ${escapeHtml(formatDate(article.published_date))}</p>
                        <div class="flex flex-wrap gap-2 mt-2">
                            <a href="${safeUrl(article.url, '#')}" target="_blank" rel="noopener noreferrer" class="btn-secondary px-3 py-1 text-sm">Ver Notícia Original</a>
                            <button data-id="${escapeHtml(article.id)}" data-action="view-news-analysis" class="btn-primary px-3 py-1 text-sm">Ver Análise IA</button>
                            ${sessionStorage.getItem('is_admin') === 'true' ? `<button data-id="${escapeHtml(article.id)}" data-action="delete-news-article" class="btn-danger px-3 py-1 text-sm">Excluir</button>` : ''}
                        </div>
                        <div id="newsAnalysisResult-${escapeHtml(article.id)}" class="analysis-content hidden">
                            <p class="font-semibold text-verde-escuro">Análise da IA:</p>
                            <p>${escapeHtml(article.analysis_result || 'Nenhuma análise disponível.')}</p>
                            <div class="mt-4">
                                <p class="font-semibold text-cinza-escuro">Esta análise foi útil?</p>
                                <div class="flex space-x-2 mt-2">
                                    <button data-rating="5" data-interaction="news_analysis" data-article-id="${escapeHtml(article.id)}" class="ai-feedback-btn btn-primary px-3 py-1 text-sm rounded-full">Muito Útil (5)</button>
                                    <button data-rating="3" data-interaction="news_analysis" data-article-id="${escapeHtml(article.id)}" class="ai-feedback-btn btn-secondary px-3 py-1 text-sm rounded-full">Razoável (3)</button>
                                    <button data-rating="1" data-interaction="news_analysis" data-article-id="${escapeHtml(article.id)}" class="ai-feedback-btn btn-danger px-3 py-1 text-sm rounded-full">Pouco Útil (1)</button>
                                </div>
                                <p id="newsFeedbackMessage-${escapeHtml(article.id)}" class="mt-2 text-sm text-cinza-escuro"></p>
                            </div>
                        </div>
                    `;
                    newsListDiv.appendChild(articleCard);
                });
            } else {
                newsListDiv.innerHTML = '<p class="text-cinza-escuro">Nenhuma notícia disponível no momento. O banco de exemplo inclui notícias fictícias.</p>';
            }
            logUserActivity('display_news_articles', 'Artigos de notícias exibidos.');
        } catch (error) {
            console.error('Erro ao exibir artigos de notícias:', error);
            if (error.message !== 'Unauthorized' && error.message !== 'Premium Required') {
                newsListDiv.innerHTML = `<p class="text-red-soft">Erro ao carregar artigos de notícias: ${escapeHtml(error.message)}.</p>`;
            }
        }
    }

    async function viewNewsAnalysis(articleId) {
        const analysisDiv = document.getElementById(`newsAnalysisResult-${articleId}`);
        analysisDiv.classList.toggle('hidden');
        logUserActivity('view_news_analysis', `Análise de notícia ID: ${articleId} visualizada.`);
    }

    async function deleteNewsArticle(id) {
        const confirmation = await showConfirm('Confirmar Exclusão', 'Tem certeza que deseja excluir esta notícia?');
        if (!confirmation) return;

        try {
            const response = await fetchProtected(`${BASE_URL}/api/news-articles/${id}`, { method: 'DELETE' });
            const data = await response.json();
            if (response.ok) {
                showMessage('Sucesso', data.message);
                displayNewsArticles();
                logUserActivity('delete_news_article', `Notícia ID: ${id} excluída.`);
            } else {
                showMessage('Erro', `Erro ao excluir notícia: ${data.error || 'Erro desconhecido'}`);
            }
        } catch (error) {
            console.error('Erro ao excluir notícia:', error);
            showMessage('Erro de Conexão', `Erro ao excluir notícia.`);
        }
    }


    // --- Admin Functions ---
    async function loadAdminDashboard() {
        logUserActivity('view_admin_dashboard', 'Visualizando painel de administração.');
        try {
            const metricsResponse = await fetchProtected(`${BASE_URL}/api/dashboard/metrics`);
            const metricsData = await metricsResponse.json();

            document.getElementById('adminMetricTotalUsers').textContent = metricsData.global_user_stats.total_registered_users;
            document.getElementById('adminMetricOnlineUsers').textContent = metricsData.global_user_stats.online_users;
            document.getElementById('adminMetricSoilAnalyses').textContent = metricsData.global_user_stats.total_soil_analyses_global;
            document.getElementById('adminMetricNewsAnalyses').textContent = metricsData.global_user_stats.total_news_analyses_global;

            const adminAvgRatingsDiv = document.getElementById('adminMetricAIAvgRatings');
            adminAvgRatingsDiv.innerHTML = '';
            if (Object.keys(metricsData.global_user_stats.average_ratings_global).length > 0) {
                for (const type in metricsData.global_user_stats.average_ratings_global) {
                    const p = document.createElement('p');
                    p.textContent = `${type.replace('_', ' ')}: ${metricsData.global_user_stats.average_ratings_global[type]} / 5`;
                    adminAvgRatingsDiv.appendChild(p);
                }
            } else {
                adminAvgRatingsDiv.textContent = 'Nenhuma avaliação disponível.';
            }

            const adminMainCulturesDiv = document.getElementById('adminMetricMainCultures');
            adminMainCulturesDiv.innerHTML = '';
            if (Object.keys(metricsData.global_user_stats.main_cultures_distribution_global).length > 0) {
                 for (const culture in metricsData.global_user_stats.main_cultures_distribution_global) {
                    const p = document.createElement('p');
                    p.textContent = `${culture}: ${metricsData.global_user_stats.main_cultures_distribution_global[culture]} produtores`;
                    adminMainCulturesDiv.appendChild(p);
                }
            } else {
                adminMainCulturesDiv.textContent = 'Nenhuma cultura principal registrada globalmente.';
            }

            const adminRegionsDiv = document.getElementById('adminMetricRegions');
            adminRegionsDiv.innerHTML = '';
            if (Object.keys(metricsData.global_user_stats.regions_distribution_global).length > 0) {
                 for (const region in metricsData.global_user_stats.regions_distribution_global) {
                    const p = document.createElement('p');
                    p.textContent = `${region}: ${metricsData.global_user_stats.regions_distribution_global[region]} produtores`;
                    adminRegionsDiv.appendChild(p);
                }
            } else {
                adminRegionsDiv.textContent = 'Nenhuma região registrada globalmente.';
            }

            const adminPropertyTypesDiv = document.getElementById('adminMetricPropertyTypes');
            adminPropertyTypesDiv.innerHTML = '';
            if (Object.keys(metricsData.global_user_stats.property_types_distribution_global).length > 0) {
                 for (const type in metricsData.global_user_stats.property_types_distribution_global) {
                    const p = document.createElement('p');
                    p.textContent = `${type}: ${metricsData.global_user_stats.property_types_distribution_global[type]} produtores`;
                    adminPropertyTypesDiv.appendChild(p);
                }
            } else {
                adminPropertyTypesDiv.textContent = 'Nenhum tipo de propriedade registrado globalmente.';
            }

            await loadAllUsersForAdminTable();

        } catch (error) {
            console.error('Erro ao carregar dashboard de admin:', error);
            if (error.message !== 'Admin Required') {
                showMessage('Erro', `Não foi possível carregar o painel de administração: ${error.message}.`);
            }
        }
    }

    async function loadAllUsersForAdminTable() {
        const usersTableBody = document.getElementById('usersTableBody');
        const usersListAdminMessage = document.getElementById('usersListAdminMessage');
        usersTableBody.innerHTML = '';
        usersListAdminMessage.textContent = 'Carregando usuários...';

        try {
            const response = await fetchProtected(`${BASE_URL}/api/admin/users`);
            const users = await response.json();
            adminUsersCache = users;

            if (users.length > 0) {
                usersListAdminMessage.textContent = '';
                users.forEach(user => {
                    const row = usersTableBody.insertRow();
                    row.className = 'user-row';
                    row.innerHTML = `
                        <td class="px-4 py-2 text-sm text-cinza-escuro">${escapeHtml(user.id)}</td>
                        <td class="px-4 py-2 text-sm text-cinza-escuro">${escapeHtml(user.email)}</td>
                        <td class="px-4 py-2 text-sm text-cinza-escuro">${escapeHtml(user.is_premium ? 'Sim' : 'Não')}</td>
                        <td class="px-4 py-2 text-sm text-cinza-escuro">${escapeHtml(user.is_admin ? 'Sim' : 'Não')}</td>
                        <td class="px-4 py-2 text-sm text-cinza-escuro">${escapeHtml(formatDate(user.last_activity_at))}</td>
                        <td class="px-4 py-2 action-buttons">
                            ${user.id !== parseInt(sessionStorage.getItem('user_id')) && !user.is_admin ? `
                                <button data-user-id="${escapeHtml(user.id)}" data-action="toggle-premium" class="${user.is_premium ? 'btn-danger' : 'btn-primary'}">
                                    ${user.is_premium ? 'Desativar Premium' : 'Ativar Premium'}
                                </button>
                            ` : '<span class="text-cinza-claro text-xs">Ações indisponíveis</span>'}
                        </td>
                    `;
                });
            } else {
                usersListAdminMessage.textContent = 'Nenhum usuário registrado.';
            }
        } catch (error) {
            console.error('Erro ao carregar usuários para admin:', error);
            if (error.message !== 'Admin Required') {
                usersListAdminMessage.textContent = `Erro ao carregar usuários: ${error.message}.`;
            }
        }
    }

    async function toggleUserPremiumStatus(userIdToToggle) {
        const targetUser = adminUsersCache.find(u => u.id == userIdToToggle);
        if (!targetUser) {
            showMessage('Erro', 'Usuário não encontrado no cache.');
            return;
        }

        const confirmMessage = targetUser.is_premium
            ? `Tem certeza que deseja DESATIVAR o status Premium para o usuário ${targetUser.email}?`
            : `Tem certeza que deseja ATIVAR o status Premium para o usuário ${targetUser.email}?`;

        const confirmation = await showConfirm('Confirmar Ação', confirmMessage);
        if (!confirmation) return;

        try {
            const response = await fetchProtected(`${BASE_URL}/api/admin/toggle_premium/${userIdToToggle}`, {
                method: 'POST'
            });
            const data = await response.json();
            if (response.ok) {
                showMessage('Sucesso', data.message);
                await loadAllUsersForAdminTable();
            } else {
                showMessage('Erro', `Erro ao alternar status premium: ${data.error || 'Erro desconhecido'}`);
            }
        } catch (error) {
            console.error('Erro ao alternar status premium:', error);
            showMessage('Erro de Conexão', `Erro ao alternar status premium: ${error.message}.`);
        }
    }

    // --- Promotion Functions ---
    async function loadPromotions() {
        const promotionsListDiv = document.getElementById('promotionsList');
        const addPromotionSection = document.getElementById('addPromotionSection');
        const isAdmin = sessionStorage.getItem('is_admin') === 'true';

        promotionsListDiv.innerHTML = '<p class="text-cinza-escuro text-center col-span-full">Carregando promoções...</p>';

        addPromotionSection.classList.toggle('hidden', !isAdmin);

        try {
            const response = await fetchProtected(`${BASE_URL}/api/promotions`);
            const promotions = await response.json();

            if (promotions.length > 0) {
                promotionsListDiv.innerHTML = '';
                promotions.forEach(promo => {
                    const promotionCard = document.createElement('div');
                    promotionCard.className = 'promotion-card';
                    promotionCard.innerHTML = `
                        <img src="${safeUrl(promo.image_url, '/static/logo_campodigital.jpg')}" alt="${escapeHtml(promo.title)}" data-fallback-image class="w-full h-auto object-cover">
                        <div class="promo-content">
                            <h3 class="promo-title">${escapeHtml(promo.title)}</h3>
                            <p class="promo-description">${escapeHtml(promo.description || 'Nenhuma descrição disponível.')}</p>
                            <a href="${safeUrl(promo.product_link, '#')}" target="_blank" rel="noopener noreferrer" class="promo-link-btn">Ver Produto</a>
                            ${isAdmin ? `
                            <div class="admin-promo-actions">
                                <button data-promotion-id="${escapeHtml(promo.id)}" data-action="delete-promotion" class="btn-danger px-2 py-1 text-xs rounded-full">Excluir Promoção</button>
                            </div>
                            ` : ''}
                        </div>
                    `;
                    promotionsListDiv.appendChild(promotionCard);
                });
            } else {
                promotionsListDiv.innerHTML = '<p class="text-cinza-escuro text-center col-span-full">Nenhuma promoção disponível no momento.</p>';
            }
            logUserActivity('view_promotions', 'Visualizando página de promoções.');
        } catch (error) {
            console.error('Erro ao carregar promoções:', error);
            promotionsListDiv.innerHTML = `<p class="text-red-soft text-center col-span-full">Erro ao carregar promoções: ${escapeHtml(error.message)}.</p>`;
        }
    }

    async function addPromotion(event) {
        event.preventDefault();
        const messageElement = document.getElementById('promotionMessage');
        messageElement.textContent = 'Adicionando promoção...';
        messageElement.className = 'mt-4 text-sm text-cinza-escuro';

        const title = document.getElementById('promotionTitle').value;
        const description = document.getElementById('promotionDescription').value;
        const productLink = document.getElementById('promotionProductLink').value;
        const imageInput = document.getElementById('promotionImageInput');

        if (imageInput.files.length > 0) {
            const file = imageInput.files[0];
            if (!file.type.startsWith('image/')) {
                showMessage('Erro', 'O arquivo selecionado não é uma imagem válida.');
                return;
            }
            if (file.size > 4 * 1024 * 1024) {
                showMessage('Erro', 'A imagem é muito grande (máx. 4 MB).');
                return;
            }

            const reader = new FileReader();
            reader.onloadend = () => sendPromotionData(title, description, reader.result, productLink, messageElement);
            reader.onerror = () => showMessage('Erro', 'Não foi possível ler a imagem.');
            reader.readAsDataURL(file);
        } else {
            await sendPromotionData(title, description, null, productLink, messageElement);
        }
    }

    async function sendPromotionData(title, description, imageBase64, productLink, messageElement) {
        try {
            const payload = { title, description, image_base64: imageBase64, product_link: productLink };
            const response = await fetchProtected(`${BASE_URL}/api/promotions`, { method: 'POST', body: JSON.stringify(payload) });
            const data = await response.json();

            if (response.ok) {
                showMessage('Sucesso', data.message);
                document.getElementById('addPromotionForm').reset();
                document.getElementById('promotionImagePreview').classList.add('hidden');
                document.getElementById('promotionImagePreview').src = '#';
                document.getElementById('promotionImageInput').value = '';
                loadPromotions();
                messageElement.textContent = data.message;
                messageElement.className = 'mt-4 text-sm text-green-600';
            } else {
                showMessage('Erro', `Erro ao adicionar promoção: ${data.error || 'Erro desconhecido'}`);
                messageElement.textContent = data.error || 'Erro desconhecido';
                messageElement.className = 'mt-4 text-sm text-red-soft';
            }
        } catch (error) {
            console.error('Erro ao adicionar promoção:', error);
            showMessage('Erro de Conexão', `Erro ao adicionar promoção: ${error.message}.`);
            messageElement.textContent = `Erro de conexão: ${error.message}.`;
            messageElement.className = 'mt-4 text-sm text-red-soft';
        }
    }


    async function deletePromotion(promotionId) {
        const confirmation = await showConfirm('Confirmar Exclusão', 'Tem certeza que deseja excluir esta promoção?');
        if (!confirmation) return;

        try {
            const response = await fetchProtected(`${BASE_URL}/api/promotions/${promotionId}`, { method: 'DELETE' });
            const data = await response.json();
            if (response.ok) {
                showMessage('Sucesso', data.message);
                loadPromotions();
            } else {
                showMessage('Erro', `Erro ao excluir promoção: ${data.error || 'Erro desconhecido'}`);
            }
        } catch (error) {
            console.error('Erro ao excluir promoção:', error);
            showMessage('Erro de Conexão', `Erro ao excluir promoção: ${error.message}.`);
        }
    }


    document.addEventListener('DOMContentLoaded', () => {
        renderApp();

        const contactModal = document.getElementById('contactModal');
        const contactUsBtn = document.getElementById('contactUsBtn');
        const closeContactModalBtn = document.getElementById('closeContactModalBtn');
        const contactForm = document.getElementById('contactForm');

        contactUsBtn.addEventListener('click', () => contactModal.classList.remove('hidden'));
        closeContactModalBtn.addEventListener('click', () => contactModal.classList.add('hidden'));

        contactForm.addEventListener('submit', (event) => {
            event.preventDefault();
            document.getElementById('contactFormMessage').textContent = 'O modo demonstração não envia mensagens.';
        });
        document.getElementById('goToRegisterBtnPricing').addEventListener('click', () => {
            showPage('authScreen');
            showRegisterForm();
        });

        document.getElementById('splashScreen').addEventListener('click', function(event) {
            const anchor = event.target.closest('a[href="#features"]');
            if (anchor) {
                event.preventDefault();
                document.querySelector(anchor.getAttribute('href')).scrollIntoView({ behavior: 'smooth' });
            }
        });


        // --- Event Listeners existentes ---
        document.getElementById('registerForm').addEventListener('submit', async (event) => {
            event.preventDefault();
            const messageElement = document.getElementById('registerMessage');
            messageElement.textContent = 'A registar...';
            messageElement.className = 'mt-4 text-sm text-cinza-escuro';

            const name = document.getElementById('registerName').value;
            const email = document.getElementById('registerEmail').value;
            const password = document.getElementById('registerPassword').value;

            try {
                const response = await fetch(`${BASE_URL}/api/register`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ name, email, password }),
                });
                const data = await response.json();

                if (response.ok) {
                    showMessage('Sucesso', data.message);
                    sessionStorage.setItem('jwt_token', data.token);
                    sessionStorage.setItem('user_id', data.user_id);
                    sessionStorage.setItem('user_email', email);
                    sessionStorage.setItem('user_name', name);
                    sessionStorage.setItem('is_premium', data.is_premium);
                    sessionStorage.setItem('is_admin', data.is_admin);
                    document.getElementById('registerForm').reset();
                    renderApp();
                } else {
                    showMessage('Erro no Registo', data.error || 'Problema no registo');
                }
            } catch (error) {
                console.error('Erro ao registar:', error);
                showMessage('Erro de Conexão', 'Erro de conexão. Tente novamente.');
            }
        });

        document.getElementById('loginForm').addEventListener('submit', async (event) => {
            event.preventDefault();
            const messageElement = document.getElementById('loginMessage');
            messageElement.textContent = 'A iniciar sessão...';
            messageElement.className = 'mt-4 text-sm text-cinza-escuro';

            const email = document.getElementById('loginEmail').value;
            const password = document.getElementById('loginPassword').value;

            try {
                const response = await fetch(`${BASE_URL}/api/login`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ email, password }),
                });
                const data = await response.json();

                if (response.ok && data.token) {
                    showMessage('Sessão Iniciada com Sucesso!', 'A sua sessão foi iniciada com sucesso.');
                    sessionStorage.setItem('jwt_token', data.token);
                    sessionStorage.setItem('user_id', data.user_id);
                    sessionStorage.setItem('user_email', email);
                    sessionStorage.setItem('user_name', data.user_name || email);
                    sessionStorage.setItem('is_premium', data.is_premium);
                    sessionStorage.setItem('is_admin', data.is_admin);
                    renderApp();
                } else {
                    showMessage('Erro no Início de Sessão', data.error || 'Email ou palavra-passe inválidos');
                }
            } catch (error) {
                console.error('Erro ao iniciar sessão:', error);
                showMessage('Erro de Conexão', 'Erro de conexão. Tente novamente.');
            }
        });

        document.getElementById('logoutBtn').addEventListener('click', logoutUser);

        document.getElementById('goToRegisterBtn').addEventListener('click', () => { showPage('authScreen'); showRegisterForm(); });
        document.getElementById('goToRegisterBtnBottom').addEventListener('click', () => { showPage('authScreen'); showRegisterForm(); });
        document.getElementById('goToLoginBtn').addEventListener('click', () => { showPage('authScreen'); showLoginForm(); });
        document.getElementById('showLoginFromRegisterBtn').addEventListener('click', showLoginForm);
        document.getElementById('showRegisterFromLoginBtn').addEventListener('click', showRegisterForm);


        document.getElementById('checkBackend').addEventListener('click', async () => {
            const statusElement = document.getElementById('backendStatus');
            statusElement.textContent = 'A verificar...';
            statusElement.className = 'mt-1 text-xs font-medium text-cinza-escuro';
            logUserActivity('check_backend_status', 'A verificar conexão do backend.');

            try {
                const response = await fetch(`${BASE_URL}/status`);
                const data = await response.json();
                if (response.ok && data.status === 'online') {
                    statusElement.textContent = `Backend: ${data.status} (v${data.version}) 🎉`;
                    statusElement.classList.add('text-green-600');
                } else {
                    statusElement.textContent = `Backend: Offline ou com erro. 😭`;
                    statusElement.classList.add('text-red-soft');
                }
            } catch (error) {
                console.error('Erro ao conectar com o backend:', error);
                statusElement.textContent = `Erro de conexão com o backend. 🚫`;
                statusElement.classList.add('text-red-soft');
            }
        });

        document.getElementById('produtorForm').addEventListener('submit', (e) => { e.preventDefault(); submitProducerForm(); });

        document.getElementById('despesaForm').addEventListener('submit', async (event) => {
            event.preventDefault();
            const id = document.getElementById('despesaIdToEdit').value;
            const method = id ? 'PUT' : 'POST';
            const url = id ? `${BASE_URL}/api/despesas/${id}` : `${BASE_URL}/api/despesas`;

            let produtorId = document.getElementById('despesaProdutorSelect').value;
            if (!produtorId) {
                showMessage('Erro', 'Por favor, selecione um produtor.');
                return;
            }

            const payload = {
                descricao: document.getElementById('despesaDescricao').value,
                valor: parseFloat(document.getElementById('despesaValor').value),
                produtor_id: parseInt(produtorId),
                categoria: document.getElementById('despesaCategoria').value
            };
            const messageElement = document.getElementById('despesaMessage');
            messageElement.textContent = 'Processando...';
            try {
                const response = await fetchProtected(url, { method: method, body: JSON.stringify(payload) });
                const data = await response.json();
                if (response.ok) {
                    showMessage('Sucesso', data.message);
                    resetDespesaForm();
                    document.getElementById('loadDespesas').click();
                    loadDashboardSummary();
                } else {
                    showMessage('Erro', `Erro: ${data.error || 'Erro desconhecido'}`);
                }
            } catch (error) {
                showMessage('Erro de Conexão', `Erro: ${error.message}`);
            }
        });

        document.getElementById('loadDespesas').addEventListener('click', async () => {
            const despesasListDiv = document.getElementById('despesasList');
            const expensesChartMessage = document.getElementById('expensesChartMessage');
            despesasListDiv.innerHTML = '<p class="text-cinza-escuro">Carregando despesas...</p>';
            expensesChartMessage.textContent = 'Carregando dados...';
            document.getElementById('expensesByCategoryChart').classList.add('hidden');
            expensesChartMessage.classList.remove('hidden');

            try {
                const response = await fetchProtected(`${BASE_URL}/api/despesas`);
                const despesas = await response.json();
                if (despesas.length > 0) {
                    despesasListDiv.innerHTML = '';
                    despesas.forEach(despesa => {
                        const produtorInfo = globalProdutores.find(p => p.id === despesa.produtor_id);
                        const produtorNome = produtorInfo ? produtorInfo.nome : `ID: ${despesa.produtor_id}`;

                        const despesaCard = document.createElement('div');
                        despesaCard.className = 'bg-branco p-4 rounded-lg shadow-md border-l-4 border-laranja flex flex-col sm:flex-row justify-between items-start sm:items-center';
                        despesaCard.innerHTML = `
                            <div class="flex-grow mb-2 sm:mb-0">
                                <p class="font-bold text-laranja text-lg">${escapeHtml(despesa.descricao)}</p>
                                <p class="text-sm text-cinza-escuro">Valor: R$ ${escapeHtml(despesa.valor.toFixed(2).replace('.', ','))} | Categoria: ${escapeHtml(despesa.categoria || 'Não informada')}</p>
                                <p class="text-sm text-cinza-escuro">Produtor: ${escapeHtml(produtorNome)}</p>
                                <p class="text-xs text-cinza-escuro mt-1">Data: ${escapeHtml(formatDate(despesa.data))}</p>
                            </div>
                            <div class="flex flex-col sm:flex-row space-y-2 sm:space-y-0 sm:space-x-2 w-full sm:w-auto mt-2 sm:mt-0">
                                <button data-id="${escapeHtml(despesa.id)}" data-action="edit-despesa" class="btn-secondary">Editar</button>
                                <button data-id="${escapeHtml(despesa.id)}" data-action="delete-despesa" class="btn-danger">Excluir</button>
                            </div>
                        `;
                        despesasListDiv.appendChild(despesaCard);
                    });
                } else {
                    despesasListDiv.innerHTML = '<p class="text-cinza-escuro">Nenhuma despesa cadastrada.</p>';
                }
                drawExpensesByCategoryChart(despesas);
            }
            catch (error) {
                console.error('Erro ao carregar despesas:', error);
                despesasListDiv.innerHTML = `<p class="text-red-soft">Erro ao carregar despesas: ${escapeHtml(error.message)}.</p>`;
                expensesChartMessage.textContent = `Erro: ${error.message}`;
            }
        });

        document.getElementById('estoqueForm').addEventListener('submit', async (event) => {
            event.preventDefault();
            const id = document.getElementById('estoqueIdToEdit').value;
            const method = id ? 'PUT' : 'POST';
            const url = id ? `${BASE_URL}/api/estoque/${id}` : `${BASE_URL}/api/estoque`;

            let produtorId = document.getElementById('estoqueProdutorSelect').value;
             if (!produtorId) {
                showMessage('Erro', 'Por favor, selecione um produtor.');
                return;
            }

            const payload = {
                item: document.getElementById('estoqueItem').value,
                quantidade: parseFloat(document.getElementById('estoqueQuantidade').value),
                unidade: document.getElementById('estoqueUnidade').value,
                produtor_id: parseInt(produtorId),
                localizacao: document.getElementById('estoqueLocalizacao').value
            };
            const messageElement = document.getElementById('estoqueMessage');
            messageElement.textContent = 'Processando...';
            try {
                const response = await fetchProtected(url, { method: method, body: JSON.stringify(payload) });
                const data = await response.json();
                if (response.ok) {
                    showMessage('Sucesso', data.message);
                    resetEstoqueForm();
                    document.getElementById('loadEstoque').click();
                    loadDashboardSummary();
                } else {
                    showMessage('Erro', `Erro: ${data.error || 'Erro desconhecido'}`);
                }
            } catch (error) {
                showMessage('Erro de Conexão', `Erro: ${error.message}`);
            }
        });

        document.getElementById('loadEstoque').addEventListener('click', async () => {
            const estoqueListDiv = document.getElementById('estoqueList');
            estoqueListDiv.innerHTML = '<p class="text-cinza-escuro">Carregando itens de estoque...</p>';

            try {
                const response = await fetchProtected(`${BASE_URL}/api/estoque`);
                const estoqueItens = await response.json();
                if (estoqueItens.length > 0) {
                    estoqueListDiv.innerHTML = '';
                    estoqueItens.forEach(item => {
                        const produtorInfo = globalProdutores.find(p => p.id === item.produtor_id);
                        const produtorNome = produtorInfo ? produtorInfo.nome : `ID: ${item.produtor_id}`;

                        const itemCard = document.createElement('div');
                        itemCard.className = 'bg-branco p-4 rounded-lg shadow-md border-l-4 border-verde-escuro flex flex-col sm:flex-row justify-between items-start sm:items-center';
                        itemCard.innerHTML = `
                            <div class="flex-grow mb-2 sm:mb-0">
                                <p class="font-bold text-verde-escuro text-lg">${escapeHtml(item.item)}</p>
                                <p class="text-sm text-cinza-escuro">ID: ${escapeHtml(item.id)} | Qtd: ${escapeHtml(item.quantidade)} ${escapeHtml(item.unidade || '')}</p>
                                <p class="text-sm text-cinza-escuro">Localização: ${escapeHtml(item.localizacao || 'Não informada')} | Produtor: ${escapeHtml(produtorNome)}</p>
                                <p class="text-xs text-cinza-escuro mt-1">Entrada: ${escapeHtml(formatDate(item.data_entrada))}</p>
                            </div>
                            <div class="flex flex-col sm:flex-row space-y-2 sm:space-y-0 sm:space-x-2 w-full sm:w-auto mt-2 sm:mt-0">
                                <button data-id="${escapeHtml(item.id)}" data-action="edit-estoque" class="btn-secondary">Editar</button>
                                <button data-id="${escapeHtml(item.id)}" data-action="delete-estoque" class="btn-danger">Excluir</button>
                            </div>
                        `;
                        estoqueListDiv.appendChild(itemCard);
                    });
                } else {
                    estoqueListDiv.innerHTML = '<p class="text-cinza-escuro">Nenhum item em estoque.</p>';
                }
            } catch (error) {
                console.error('Erro ao carregar itens de estoque:', error);
                if (error.message !== 'Unauthorized' && error.message !== 'Premium Required') {
                    estoqueListDiv.innerHTML = `<p class="text-red-soft">Erro ao carregar itens de estoque: ${escapeHtml(error.message)}.</p>`;
                }
            }
        });

        document.getElementById('plantioForm').addEventListener('submit', async (event) => {
            event.preventDefault();
            const id = document.getElementById('plantioIdToEdit').value;
            const method = id ? 'PUT' : 'POST';
            const url = id ? `${BASE_URL}/api/plantios/${id}` : `${BASE_URL}/api/plantios`;

             let produtorId = document.getElementById('plantioProdutorSelect').value;
             if (!produtorId) {
                showMessage('Erro', 'Por favor, selecione um produtor.');
                return;
            }

            const payload = {
                cultura: document.getElementById('plantioCultura').value,
                area_ha: parseFloat(document.getElementById('plantioArea').value),
                data_plantio: document.getElementById('plantioDataPlantio').value,
                data_colheita_prevista: document.getElementById('plantioDataColheitaPrevista').value || null,
                status: document.getElementById('plantioStatus').value,
                observacoes: document.getElementById('plantioObservacoes').value,
                produtor_id: parseInt(produtorId)
            };
            const messageElement = document.getElementById('plantioMessage');
            messageElement.textContent = 'Processando...';
            try {
                const response = await fetchProtected(url, { method: method, body: JSON.stringify(payload) });
                const data = await response.json();
                if (response.ok) {
                    showMessage('Sucesso', data.message);
                    resetPlantioForm();
                    document.getElementById('loadPlantios').click();
                    loadDashboardSummary();
                } else {
                    showMessage('Erro', `Erro: ${data.error || 'Erro desconhecido'}`);
                }
            } catch (error) {
                showMessage('Erro de Conexão', `Erro: ${error.message}`);
            }
        });

        document.getElementById('loadPlantios').addEventListener('click', async () => {
            const plantiosListDiv = document.getElementById('plantiosList');
            const areaChartMessage = document.getElementById('areaChartMessage');
            const monthlyAreaChartMessage = document.getElementById('monthlyAreaChartMessage');
            plantiosListDiv.innerHTML = '<p class="text-cinza-escuro">Carregando plantios...</p>';
            areaChartMessage.textContent = 'Carregando dados...';
            monthlyAreaChartMessage.textContent = 'Carregando dados...';

            try {
                const response = await fetchProtected(`${BASE_URL}/api/plantios`);
                const plantios = await response.json();
                if (plantios.length > 0) {
                    plantiosListDiv.innerHTML = '';
                    plantios.forEach(plantio => {
                        const produtorInfo = globalProdutores.find(p => p.id === plantio.produtor_id);
                        const produtorNome = produtorInfo ? produtorInfo.nome : `ID: ${plantio.produtor_id}`;

                        const plantioCard = document.createElement('div');
                        plantioCard.className = 'bg-branco p-4 rounded-lg shadow-md border-l-4 border-verde-escuro flex flex-col sm:flex-row justify-between items-start sm:items-center';
                        plantioCard.innerHTML = `
                            <div class="flex-grow mb-2 sm:mb-0">
                                <p class="font-bold text-verde-escuro text-lg">${escapeHtml(plantio.cultura)}</p>
                                <p class="text-sm text-cinza-escuro">ID: ${escapeHtml(plantio.id)} | Área: ${escapeHtml(plantio.area_ha)} ha | Status: ${escapeHtml(plantio.status)}</p>
                                <p class="text-sm text-cinza-escuro">Plantio: ${escapeHtml(formatDate(plantio.data_plantio))} | Colheita Prevista: ${escapeHtml(formatDate(plantio.data_colheita_prevista))}</p>
                                <p class="text-xs text-cinza-escuro mt-1">Produtor: ${escapeHtml(produtorNome)} | Observações: ${escapeHtml(plantio.observacoes || 'N/A')}</p>
                            </div>
                            <div class="flex flex-col sm:flex-row space-y-2 sm:space-y-0 sm:space-x-2 w-full sm:w-auto mt-2 sm:mt-0">
                                <button data-id="${escapeHtml(plantio.id)}" data-action="edit-plantio" class="btn-secondary">Editar</button>
                                <button data-id="${escapeHtml(plantio.id)}" data-action="delete-plantio" class="btn-danger">Excluir</button>
                            </div>
                        `;
                        plantiosListDiv.appendChild(plantioCard);
                    });
                } else {
                    plantiosListDiv.innerHTML = '<p class="text-cinza-escuro">Nenhum registro de plantio.</p>';
                }
                drawAreaByCultureChart(plantios);
                drawMonthlyAreaChart(plantios);
            } catch (error) {
                console.error('Erro ao carregar plantios:', error);
                plantiosListDiv.innerHTML = `<p class="text-red-soft">Erro ao carregar plantios: ${escapeHtml(error.message)}.</p>`;
                areaChartMessage.textContent = `Erro: ${error.message}`;
                monthlyAreaChartMessage.textContent = `Erro: ${error.message}`;
            }
        });

        document.getElementById('loadMetricsBtn').addEventListener('click', loadMetricsPageData);

        document.getElementById('soilAnalysisForm').addEventListener('submit', async (event) => {
            event.preventDefault();
            const messageElement = document.getElementById('soilAnalysisMessage');
            const resultDiv = document.getElementById('soilAnalysisResult');
            const resultText = document.getElementById('soilAnalysisText');
            const soilFeedbackMessage = document.getElementById('soilFeedbackMessage');

            messageElement.textContent = 'Validando a imagem para o exemplo local.';
            messageElement.className = 'mt-4 text-sm text-cinza-escuro';
            resultDiv.classList.add('hidden');
            resultText.textContent = '';
            soilFeedbackMessage.textContent = '';

            const fileInput = document.getElementById('soilImageInput');
            const file = fileInput.files[0];

            if (!file) {
                messageElement.textContent = 'Por favor, selecione uma imagem.';
                messageElement.className = 'mt-4 text-sm text-red-soft';
                return;
            }
            if (!file.type.startsWith('image/')) {
                messageElement.textContent = 'Arquivo inválido. Selecione uma imagem.';
                messageElement.className = 'mt-4 text-sm text-red-soft';
                return;
            }
            if (file.size > 4 * 1024 * 1024) {
                messageElement.textContent = 'Imagem muito grande (máx. 4 MB).';
                messageElement.className = 'mt-4 text-sm text-red-soft';
                return;
            }

            const reader = new FileReader();
            reader.onloadend = async () => {
                const base64Image = reader.result.split(',')[1];
                try {
                    const response = await fetchProtected(`${BASE_URL}/api/soil-analysis`, {
                        method: 'POST',
                        body: JSON.stringify({ image: base64Image, mime_type: file.type }),
                    });
                    const data = await response.json();
                    if (response.ok) {
                        messageElement.textContent = 'Exemplo carregado.';
                        messageElement.className = 'mt-4 text-sm text-green-600';
                        resultDiv.classList.remove('hidden');
                        resultText.textContent = data.analysis_result;
                    } else {
                        messageElement.textContent = `Erro: ${data.error || 'Problema ao analisar'}`;
                        messageElement.className = 'mt-4 text-sm text-red-soft';
                    }
                } catch (error) {
                    if (error.message !== 'Unauthorized' && error.message !== 'Premium Required') {
                        messageElement.textContent = `Erro de conexão: ${error.message}.`;
                        messageElement.className = 'mt-4 text-sm text-red-soft';
                    }
                }
            };
            reader.readAsDataURL(file);
        });


        document.getElementById('loadAllUsersBtn').addEventListener('click', loadAllUsersForAdminTable);

        document.getElementById('usersTableBody').addEventListener('click', (event) => {
            const target = event.target;
            if (target.dataset.action === 'toggle-premium') {
                toggleUserPremiumStatus(target.dataset.userId);
            }
        });

        document.getElementById('allProdutoresAdminSection').addEventListener('click', (event) => {
            const target = event.target;
            const action = target.dataset.action;
            const id = target.dataset.id;
            if (action === 'edit-any-produtor') editAnyProdutorAsAdmin(id);
            else if (action === 'delete-any-produtor') deleteAnyProdutorAsAdmin(id);
        });
        document.getElementById('loadAllProdutoresAdmin').addEventListener('click', loadAllProdutoresForAdminTable);


        document.getElementById('chatInput').addEventListener('keypress', function(event) {
            if (event.key === 'Enter') {
                document.getElementById('chatSendBtn').click();
            }
        });

        document.getElementById('chatSendBtn').addEventListener('click', async () => {
            const chatInput = document.getElementById('chatInput');
            const userMessage = chatInput.value.trim();
            if (!userMessage) return;

            const chatMessagesDiv = document.getElementById('chatMessages');
            const chatMessageElement = document.getElementById('chatMessage');

            const userBubble = document.createElement('div');
            userBubble.className = 'chat-message-bubble chat-message-user';
            userBubble.textContent = userMessage;
            chatMessagesDiv.appendChild(userBubble);
            chatMessagesDiv.scrollTop = chatMessagesDiv.scrollHeight;

            chatInput.value = '';
            chatMessageElement.textContent = 'Amigo do Campo está digitando...';
            chatMessageElement.className = 'mt-4 text-sm text-cinza-escuro';

            try {
                const response = await fetchProtected(`${BASE_URL}/api/chat/amigo_do_campo`, {
                    method: 'POST',
                    body: JSON.stringify({ message: userMessage }),
                });
                const data = await response.json();

                if (response.ok) {
                    const aiBubble = document.createElement('div');
                    aiBubble.className = 'chat-message-bubble chat-message-ai';
                    aiBubble.textContent = data.response;
                    chatMessagesDiv.appendChild(aiBubble);
                    chatMessagesDiv.scrollTop = chatMessagesDiv.scrollHeight;
                    chatMessageElement.textContent = '';
                } else {
                    chatMessageElement.textContent = `Erro: ${data.error || 'Erro desconhecido'}`;
                }
            } catch (error) {
                chatMessageElement.textContent = `Erro de conexão: ${error.message}.`;
            }
        });

        document.getElementById('addPromotionForm').addEventListener('submit', addPromotion);
        document.getElementById('loadPromotionsBtn').addEventListener('click', loadPromotions);

        document.getElementById('promotionsList').addEventListener('click', (event) => {
            const target = event.target;
            if (target.dataset.action === 'delete-promotion') {
                deletePromotion(target.dataset.promotionId);
            }
        });

        const promotionImageUploadArea = document.getElementById('promotionImageUploadArea');
        const promotionImageInput = document.getElementById('promotionImageInput');
        const promotionImagePreview = document.getElementById('promotionImagePreview');
        const imageUploadMessage = document.getElementById('imageUploadMessage');

        promotionImageUploadArea.addEventListener('click', () => promotionImageInput.click());
        ['dragenter', 'dragover', 'dragleave', 'drop'].forEach(eventName => {
            promotionImageUploadArea.addEventListener(eventName, (e) => { e.preventDefault(); e.stopPropagation(); }, false);
            document.body.addEventListener(eventName, (e) => { e.preventDefault(); e.stopPropagation(); }, false);
        });
        ['dragenter', 'dragover'].forEach(eventName => {
            promotionImageUploadArea.addEventListener(eventName, () => promotionImageUploadArea.classList.add('drag-over'), false);
        });
        ['dragleave', 'drop'].forEach(eventName => {
            promotionImageUploadArea.addEventListener(eventName, () => promotionImageUploadArea.classList.remove('drag-over'), false);
        });

        promotionImageUploadArea.addEventListener('drop', (e) => handleFiles(e.dataTransfer.files), false);
        promotionImageInput.addEventListener('change', (e) => handleFiles(e.target.files));

        function handleFiles(files) {
            if (files.length === 0) {
                imageUploadMessage.textContent = '';
                promotionImagePreview.classList.add('hidden');
                return;
            }
            const file = files[0];
            if (!file.type.startsWith('image/')) {
                imageUploadMessage.textContent = 'Arquivo inválido. Selecione uma imagem.';
                return;
            }
            if (file.size > 4 * 1024 * 1024) {
                imageUploadMessage.textContent = 'Imagem muito grande. Máx: 5MB.';
                return;
            }
            imageUploadMessage.textContent = '';
            const reader = new FileReader();
            reader.onload = (e) => {
                promotionImagePreview.src = e.target.result;
                promotionImagePreview.classList.remove('hidden');
                currentPromotionImageBase64 = e.target.result;
            };
            reader.readAsDataURL(file);
        }

        document.getElementById('despesasPage').addEventListener('click', (event) => {
            const target = event.target;
            const action = target.dataset.action;
            const id = target.dataset.id;
            if (action === 'edit-despesa') editDespesa(id);
            else if (action === 'delete-despesa') deleteDespesa(id);
        });

        document.getElementById('estoquePage').addEventListener('click', (event) => {
            const target = event.target;
            const action = target.dataset.action;
            const id = target.dataset.id;
            if (action === 'edit-estoque') editEstoque(id);
            else if (action === 'delete-estoque') deleteEstoque(id);
        });

        document.getElementById('plantioPage').addEventListener('click', (event) => {
            const target = event.target;
            const action = target.dataset.action;
            const id = target.dataset.id;
            if (action === 'edit-plantio') editPlantio(id);
            else if (action === 'delete-plantio') deletePlantio(id);
        });

        document.getElementById('newsPage').addEventListener('click', (event) => {
            const target = event.target;
            if (target.dataset.action === 'view-news-analysis') viewNewsAnalysis(target.dataset.id);
            if (target.classList.contains('ai-feedback-btn') && target.dataset.interaction === 'news_analysis') {
                const rating = parseInt(target.dataset.rating);
                const articleId = target.dataset.articleId;
                submitAIFeedback('news_analysis', rating, null, articleId);
                document.getElementById(`newsFeedbackMessage-${articleId}`).textContent = 'O seu feedback foi enviado!';
            }
            if (target.dataset.action === 'delete-news-article') {
                deleteNewsArticle(target.dataset.id);
            }
        });

        document.getElementById('soil-analysisPage').addEventListener('click', (event) => {
            const target = event.target;
            if (target.classList.contains('ai-feedback-btn') && target.dataset.interaction === 'soil_analysis') {
                const rating = parseInt(target.dataset.rating);
                submitAIFeedback('soil_analysis', rating);
                document.getElementById('soilFeedbackMessage').textContent = 'O seu feedback foi enviado!';
            }
        });

        document.querySelectorAll('.sidebar-nav a').forEach(link => {
            link.addEventListener('click', (e) => {
                e.preventDefault();
                showPage(link.dataset.page + 'Page');
            });
        });

        // COLE ESTE BLOCO DENTRO DO SEU 'DOMContentLoaded' EXISTENTE

        document.getElementById('animalForm').addEventListener('submit', async (event) => {
            event.preventDefault(); // Impede o recarregamento da página
            const id = document.getElementById('animalIdToEdit').value;
            const method = id ? 'PUT' : 'POST';
            const url = id ? `${BASE_URL}/api/animais/${id}` : `${BASE_URL}/api/animais`;

            const payload = {
                identificacao: document.getElementById('animalIdentificacao').value,
                especie: document.getElementById('animalEspecie').value,
                raca: document.getElementById('animalRaca').value,
                sexo: document.getElementById('animalSexo').value,
                data_nascimento: document.getElementById('animalDataNascimento').value || null,
                status: document.getElementById('animalStatus').value,
                observacoes: document.getElementById('animalObservacoes').value,
            };
            const messageElement = document.getElementById('animalMessage');
            messageElement.textContent = 'Processando...';
            try {
                const response = await fetchProtected(url, { method: method, body: JSON.stringify(payload) });
                const data = await response.json();
                if (response.ok) {
                    showMessage('Sucesso', data.message);
                    resetAnimalForm();
                    document.getElementById('loadAnimais').click(); // Recarrega a lista
                } else {
                    showMessage('Erro', `Erro: ${data.error || 'Erro desconhecido'}`);
                }
            } catch (error) {
                showMessage('Erro de Conexão', `Erro: ${error.message}`);
            }
        });

        document.getElementById('loadAnimais').addEventListener('click', loadAnimais);

        document.getElementById('animaisPage').addEventListener('click', (event) => {
            const target = event.target;
            const action = target.dataset.action;
            const id = target.dataset.id;
            if (action === 'edit-animal') editAnimal(id);
            else if (action === 'delete-animal') deleteAnimal(id);
        });

        document.getElementById('dashboardContent').addEventListener('click', (event) => {
            const button = event.target.closest('[data-page-nav]');
            if (button) {
                event.preventDefault();
                showPage(button.dataset.pageNav + 'Page');
            }
        });


    // Funções de Gráfico
    function drawExpensesByCategoryChart(despesas) {
        const chartCanvas = document.getElementById('expensesByCategoryChart');
        const messageElement = document.getElementById('expensesChartMessage');
        if (typeof Chart === 'undefined') {
            messageElement.textContent = 'Gráfico indisponível no momento.';
            messageElement.classList.remove('hidden');
            chartCanvas.classList.add('hidden');
            return;
        }

        if (!despesas || despesas.length === 0) {
            messageElement.textContent = 'Nenhuma despesa para exibir o gráfico.';
            messageElement.classList.remove('hidden');
            chartCanvas.classList.add('hidden');
            if (expensesChartInstance) { expensesChartInstance.destroy(); }
            return;
        }
        messageElement.classList.add('hidden');
        chartCanvas.classList.remove('hidden');

        const expensesMap = {};
        despesas.forEach(despesa => {
            const category = despesa.categoria || 'Outros';
            expensesMap[category] = (expensesMap[category] || 0) + despesa.valor;
        });

        const labels = Object.keys(expensesMap);
        const data = Object.values(expensesMap);
        const backgroundColors = getRandomColors(labels.length);

        if (expensesChartInstance) { expensesChartInstance.destroy(); }

        expensesChartInstance = new Chart(chartCanvas, {
            type: 'bar',
            data: {
                labels: labels,
                datasets: [{
                    label: 'Valor (R$)',
                    data: data,
                    backgroundColor: backgroundColors,
                    borderColor: backgroundColors.map(color => color.replace('0.8', '1')),
                    borderWidth: 1
                }]
            },
            options: {
                responsive: true, maintainAspectRatio: false,
                plugins: {
                    legend: { display: false },
                    title: { display: true, text: 'Despesas por Categoria', font: { size: 16 } },
                    tooltip: { callbacks: { label: (c) => `${c.label}: ${new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(c.raw)}` } }
                },
                scales: {
                    y: { beginAtZero: true, ticks: { callback: (v) => new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(v) } }
                }
            }
        });
    }
    function drawAreaByCultureChart(plantios) {
        const chartCanvas = document.getElementById('areaByCultureChart');
        const messageElement = document.getElementById('areaChartMessage');
        if (typeof Chart === 'undefined') {
            messageElement.textContent = 'Gráfico indisponível no momento.';
            messageElement.classList.remove('hidden');
            chartCanvas.classList.add('hidden');
            return;
        }

        if (!plantios || plantios.length === 0) {
            messageElement.textContent = 'Nenhum plantio para exibir o gráfico.';
            messageElement.classList.remove('hidden');
            chartCanvas.classList.add('hidden');
            if (areaCultureChartInstance) { areaCultureChartInstance.destroy(); }
            return;
        }
        messageElement.classList.add('hidden');
        chartCanvas.classList.remove('hidden');

        const areaMap = Object.create(null);
        plantios.forEach(plantio => {
            const culture = plantio.cultura || 'Não Definida';
            areaMap[culture] = (areaMap[culture] || 0) + plantio.area_ha;
        });

        // --- COLE ESTE BLOCO DE CÓDIGO JAVASCRIPT NO FINAL DO SEU SCRIPT ---

// --- CRUD Operations for Animais ---



        const labels = Object.keys(areaMap);
        const data = Object.values(areaMap);
        const backgroundColors = getRandomColors(labels.length);

        if (areaCultureChartInstance) { areaCultureChartInstance.destroy(); }

        areaCultureChartInstance = new Chart(chartCanvas, {
            type: 'pie',
            data: {
                labels: labels,
                datasets: [{
                    label: 'Área (ha)',
                    data: data,
                    backgroundColor: backgroundColors,
                    borderColor: '#ffffff',
                    borderWidth: 2
                }]
            },
            options: {
                responsive: true, maintainAspectRatio: false,
                plugins: {
                    legend: { position: 'right' },
                    title: { display: true, text: 'Área Plantada por Cultura', font: { size: 16 } },
                    tooltip: { callbacks: { label: (c) => { const total = c.chart.data.datasets[0].data.reduce((a, b) => a + b, 0); const perc = (c.raw / total * 100).toFixed(2); return `${c.label}: ${c.raw} ha (${perc}%)`; } } }
                }
            }
        });
    }
    function drawMonthlyAreaChart(plantios) {
        const chartCanvas = document.getElementById('monthlyAreaChart');
        const messageElement = document.getElementById('monthlyAreaChartMessage');
        if (typeof Chart === 'undefined') {
            messageElement.textContent = 'Gráfico indisponível no momento.';
            messageElement.classList.remove('hidden');
            chartCanvas.classList.add('hidden');
            return;
        }

        if (!plantios || plantios.length === 0) {
            messageElement.textContent = 'Nenhum plantio para exibir o gráfico.';
            messageElement.classList.remove('hidden');
            chartCanvas.classList.add('hidden');
            if (monthlyAreaChartInstance) { monthlyAreaChartInstance.destroy(); }
            return;
        }
        messageElement.classList.add('hidden');
        chartCanvas.classList.remove('hidden');

        const monthlyAreaMap = {};
        plantios.forEach(plantio => {
            const plantioDate = new Date(plantio.data_plantio + 'T00:00:00-03:00');
            const yearMonth = `${plantioDate.getFullYear()}-${(plantioDate.getMonth() + 1).toString().padStart(2, '0')}`;
            monthlyAreaMap[yearMonth] = (monthlyAreaMap[yearMonth] || 0) + plantio.area_ha;
        });

        const sortedLabels = Object.keys(monthlyAreaMap).sort();
        const sortedData = sortedLabels.map(label => monthlyAreaMap[label]);

        if (monthlyAreaChartInstance) { monthlyAreaChartInstance.destroy(); }

        monthlyAreaChartInstance = new Chart(chartCanvas, {
            type: 'line',
            data: {
                labels: sortedLabels,
                datasets: [{
                    label: 'Área Total Plantada (ha)',
                    data: sortedData,
                    fill: true,
                    backgroundColor: 'rgba(26, 82, 48, 0.2)',
                    borderColor: 'rgba(26, 82, 48, 1)',
                    tension: 0.1
                }]
            },
            options: {
                responsive: true, maintainAspectRatio: false,
                plugins: {
                    title: { display: true, text: 'Evolução da Área Plantada', font: { size: 16 } },
                    tooltip: { callbacks: { label: (c) => `${c.label}: ${c.raw} ha` } }
                },
                scales: {
                    y: { beginAtZero: true, title: { display: true, text: 'Hectares (ha)' } }
                }
            }
        });
    }
});

