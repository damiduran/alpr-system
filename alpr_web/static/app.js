/* ==========================================================================
   ALPR System v3.0 - Frontend Application State & Controllers
   ========================================================================== */

// Application State
const state = {
    user: null,
    detections: [],
    originalDetections: [],
    searchQuery: '',
    visibleColumns: [
        'plate_number',
        'confidence',
        'vehicle_make',
        'vehicle_model',
        'vehicle_color',
        'detection_date',
        'detection_time'
    ],
    sortBy: null,
    sortOrder: 'none', // 'asc', 'desc', 'none'
    topVehiclesWindow: '30d',
    topVehiclesData: null,
    topVehiclesCollapsed: false,
    userSubmissionsWindow: '30d',
    userSubmissionsData: null,
    userSubmissionsCollapsed: false,
    submitterFilter: null, // { key, label, window }
    tagsByPlate: {},
    activeTagModal: {
        plate: '',
        specs: '',
        selectedCategory: '',
        existingCategory: '',
        existingNotes: ''
    },
    activeImageModalPlate: ''
};

const VEHICLE_TAG_OPTIONS = [
    {
        category: 'AUTHORISED',
        label: 'Authorised',
        icon: 'fa-circle-check',
        description: 'Approved to use visitor parking (contractor, exception, or authorised visitor)',
        autoAlert: false
    },
    {
        category: 'RESIDENT',
        label: 'Resident',
        icon: 'fa-house-user',
        description: 'Building resident — not permitted in visitor parking unless Authorised',
        autoAlert: false
    },
    {
        category: 'VISITOR_WARNING',
        label: 'Visitor Warning',
        icon: 'fa-triangle-exclamation',
        description: 'Visitor cautioned for parking or By-Law 50 compliance',
        autoAlert: false
    },
    {
        category: 'WATCHLIST',
        label: 'Watchlist',
        icon: 'fa-eye',
        description: 'Monitor closely on entry',
        autoAlert: true
    },
    {
        category: 'BANNED',
        label: 'Banned',
        icon: 'fa-ban',
        description: 'Prohibited vehicle on property',
        autoAlert: true
    }
];

const TOP_WINDOW_LABELS = {
    '7d': 'Last 7 days',
    '15d': 'Last 15 days',
    '30d': 'Last 30 days',
    '60d': 'Last 60 days',
    '90d': 'Last 90 days',
    'all': 'All time'
};

// Column Label Map
const columnLabels = {
    'plate_number': 'Plate Number',
    'confidence': 'Confidence',
    'vehicle_make': 'Make',
    'vehicle_model': 'Model',
    'vehicle_color': 'Color',
    'body_type': 'Body Type',
    'orientation': 'Orientation',
    'year': 'Year',
    'detection_date': 'Sighting Date',
    'detection_time': 'Sighting Time'
};

// DOM Elements Cache
const dom = {
    loginView: document.getElementById('login-view'),
    dashboardView: document.getElementById('dashboard-view'),
    googleSigninBtn: document.getElementById('google-signin-btn'),
    webviewWarning: document.getElementById('webview-warning'),
    loginWarning: document.getElementById('login-warning'),
    loginLoading: document.getElementById('login-loading'),
    loginError: document.getElementById('login-error'),
    errorText: document.getElementById('error-text'),
    
    mobileMenuBtn: document.getElementById('mobile-menu-btn'),
    headerRight: document.getElementById('header-right'),
    usernameDisplay: document.getElementById('username-display'),
    userBadge: document.getElementById('user-badge'),
    logoutBtn: document.getElementById('logout-btn'),
    usersBtn: document.getElementById('users-btn'),
    usersPanel: document.getElementById('users-panel'),
    closeUsersBtn: document.getElementById('close-users-btn'),
    addUserForm: document.getElementById('add-user-form'),
    newUserEmail: document.getElementById('new-user-email'),
    newUserTelegram: document.getElementById('new-user-telegram'),
    newUserRole: document.getElementById('new-user-role'),
    userMgmtMsg: document.getElementById('user-mgmt-msg'),
    usersTableBody: document.getElementById('users-table-body'),
    deleteBtn: document.getElementById('delete-btn'),
    exportBtn: document.getElementById('export-btn'),
    
    searchPlate: document.getElementById('search-plate'),
    refreshBtn: document.getElementById('refresh-btn'),
    colSelectorTrigger: document.getElementById('col-selector-trigger'),
    colSelectorDropdown: document.getElementById('col-selector-dropdown'),
    checkboxGroup: document.querySelector('.checkbox-group'),
    
    tableHeaders: document.getElementById('table-headers'),
    tableBody: document.getElementById('table-body'),
    mobileCardsContainer: document.getElementById('mobile-cards-container'),
    detectionsSection: document.getElementById('detections-section'),

    topVehiclesSection: document.getElementById('top-vehicles-section'),
    topVehiclesSummary: document.getElementById('top-vehicles-summary'),
    topVehiclesTimeframes: document.getElementById('top-vehicles-timeframes'),
    topVehiclesBody: document.getElementById('top-vehicles-body'),
    topVehiclesList: document.getElementById('top-vehicles-list'),
    toggleTopVehiclesBtn: document.getElementById('toggle-top-vehicles-btn'),
    topVehiclesFilterHint: document.getElementById('top-vehicles-filter-hint'),
    activeFilterPrefix: document.getElementById('active-filter-prefix'),
    activeFilterPlate: document.getElementById('active-filter-plate'),
    activeFilterExtra: document.getElementById('active-filter-extra'),
    activeFilterCount: document.getElementById('active-filter-count'),
    clearTopFilterBtn: document.getElementById('clear-top-filter-btn'),

    userSubmissionsSection: document.getElementById('user-submissions-section'),
    userSubmissionsSummary: document.getElementById('user-submissions-summary'),
    userSubmissionsTimeframes: document.getElementById('user-submissions-timeframes'),
    userSubmissionsBody: document.getElementById('user-submissions-body'),
    userSubmissionsList: document.getElementById('user-submissions-list'),
    userSubmissionsLegacyNote: document.getElementById('user-submissions-legacy-note'),
    toggleUserSubmissionsBtn: document.getElementById('toggle-user-submissions-btn'),
    
    imageModal: document.getElementById('image-modal'),
    modalImage: document.getElementById('modal-image'),
    modalLoading: document.getElementById('modal-loading'),
    modalPlate: document.getElementById('modal-plate'),
    modalConfidence: document.getElementById('modal-confidence'),
    modalVehicle: document.getElementById('modal-vehicle'),
    modalTimestamp: document.getElementById('modal-timestamp'),
    modalTagDisplay: document.getElementById('modal-tag-display'),
    modalTagBtn: document.getElementById('modal-tag-btn'),
    modalClose: document.querySelector('.modal-close'),

    tagModal: document.getElementById('tag-modal'),
    tagModalClose: document.getElementById('tag-modal-close'),
    tagModalPlate: document.getElementById('tag-modal-plate'),
    tagModalSpecs: document.getElementById('tag-modal-specs'),
    tagOptionsList: document.getElementById('tag-options-list'),
    tagNotesInput: document.getElementById('tag-notes-input'),
    tagModalFeedback: document.getElementById('tag-modal-feedback'),
    tagRemoveBtn: document.getElementById('tag-remove-btn'),
    tagCancelBtn: document.getElementById('tag-cancel-btn'),
    tagSaveBtn: document.getElementById('tag-save-btn'),
    alprToast: document.getElementById('alpr-toast')
};

let gsiInitialized = false;
let gsiClientIdCache = '';
let lastRenderedGoogleBtnWidth = 0;

// Initialize Application
document.addEventListener('DOMContentLoaded', () => {
    detectRestrictedWebview();
    initGoogleSignIn();
    checkSession();
    registerEventListeners();
    initColumnCheckboxes();
    if ('serviceWorker' in navigator) {
        navigator.serviceWorker.register('/sw.js').catch(() => {});
    }
});

function detectRestrictedWebview() {
    const ua = navigator.userAgent || '';
    if (/FBAN|FBAV|Instagram|Line\/|MicroMessenger|Snapchat/i.test(ua) && dom.webviewWarning) {
        dom.webviewWarning.classList.remove('hidden');
    }
}

// --- AUTHENTICATION FLOWS (Google OAuth 2.0) ---

async function initGoogleSignIn() {
    try {
        const res = await fetch('/api/auth/config');
        const cfg = await res.json();
        const clientId = (cfg.google_client_id || '').trim();
        if (!clientId) {
            if (dom.loginWarning) dom.loginWarning.classList.remove('hidden');
            return;
        }
        gsiClientIdCache = clientId;
        renderGoogleButtonWithRetry(clientId, 0);
    } catch (e) {
        console.error('Failed to fetch Google Auth config:', e);
    }
}

function computeGoogleButtonWidth() {
    const container = dom.googleSigninBtn;
    const available = container ? Math.floor(container.getBoundingClientRect().width) : Math.floor(window.innerWidth - 72);
    return Math.max(220, Math.min(340, available || 280));
}

function renderResponsiveGoogleButton() {
    if (!dom.googleSigninBtn || !window.google || !window.google.accounts || !window.google.accounts.id) return;
    const width = computeGoogleButtonWidth();
    if (Math.abs(width - lastRenderedGoogleBtnWidth) < 8 && lastRenderedGoogleBtnWidth > 0) return;
    lastRenderedGoogleBtnWidth = width;
    dom.googleSigninBtn.innerHTML = '';
    window.google.accounts.id.renderButton(dom.googleSigninBtn, {
        theme: 'outline',
        size: 'large',
        width: width,
        text: 'signin_with',
        shape: 'rectangular',
        logo_alignment: 'left'
    });
}

function renderGoogleButtonWithRetry(clientId, attempt) {
    if (window.google && window.google.accounts && window.google.accounts.id) {
        if (!gsiInitialized) {
            window.google.accounts.id.initialize({
                client_id: clientId,
                callback: handleGoogleCredentialResponse,
                context: 'signin',
                ux_mode: 'popup',
                auto_select: false,
                itp_support: true,
                use_fedcm_for_prompt: true
            });
            gsiInitialized = true;
        }
        renderResponsiveGoogleButton();
    } else if (attempt < 25) {
        setTimeout(() => renderGoogleButtonWithRetry(clientId, attempt + 1), 200);
    }
}

let googleBtnResizeTimer;
window.addEventListener('resize', () => {
    if (!gsiInitialized || !dom.loginView || !dom.loginView.classList.contains('active')) return;
    clearTimeout(googleBtnResizeTimer);
    googleBtnResizeTimer = setTimeout(renderResponsiveGoogleButton, 180);
});

async function handleGoogleCredentialResponse(response) {
    dom.loginError.classList.add('hidden');
    if (dom.loginLoading) dom.loginLoading.classList.remove('hidden');
    if (dom.googleSigninBtn) dom.googleSigninBtn.classList.add('hidden');

    try {
        const res = await fetch('/api/auth/google', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ credential: response.credential })
        });
        const data = await res.json();

        if (res.ok) {
            transitionToDashboard(data.user);
        } else {
            showLoginError(data.error || 'Authentication failed. Access denied.');
        }
    } catch (err) {
        showLoginError('Network error. Cannot reach server.');
    } finally {
        if (dom.loginLoading) dom.loginLoading.classList.add('hidden');
        if (dom.googleSigninBtn) dom.googleSigninBtn.classList.remove('hidden');
    }
}

async function checkSession() {
    try {
        const response = await fetch('/api/auth/me');
        const data = await response.json();
        
        if (data.authenticated) {
            transitionToDashboard(data.user);
        } else {
            transitionToLogin();
        }
    } catch (e) {
        console.error('Session check failed:', e);
        transitionToLogin();
    }
}

function closeMobileNav() {
    if (!dom.headerRight || !dom.mobileMenuBtn) return;
    dom.headerRight.classList.remove('open');
    dom.mobileMenuBtn.setAttribute('aria-expanded', 'false');
    dom.mobileMenuBtn.innerHTML = '<i class="fa-solid fa-bars"></i>';
}

function getSelectedDetectionIds() {
    const tableChecked = dom.tableBody ? Array.from(dom.tableBody.querySelectorAll('.row-checkbox:checked')) : [];
    const cardChecked = dom.mobileCardsContainer ? Array.from(dom.mobileCardsContainer.querySelectorAll('.mobile-row-checkbox:checked')) : [];
    const idSet = new Set();
    [...tableChecked, ...cardChecked].forEach(cb => {
        const parsed = parseInt(cb.value, 10);
        if (!Number.isNaN(parsed)) idSet.add(parsed);
    });
    return Array.from(idSet);
}

function syncRowCheckbox(id, checked) {
    if (dom.tableBody) {
        const tCb = dom.tableBody.querySelector(`.row-checkbox[value="${id}"]`);
        if (tCb) tCb.checked = checked;
    }
    if (dom.mobileCardsContainer) {
        const cCb = dom.mobileCardsContainer.querySelector(`.mobile-row-checkbox[value="${id}"]`);
        if (cCb) cCb.checked = checked;
    }
}

function registerEventListeners() {
    // Mobile Navigation Menu Toggle
    if (dom.mobileMenuBtn && dom.headerRight) {
        dom.mobileMenuBtn.addEventListener('click', () => {
            const isOpen = dom.headerRight.classList.toggle('open');
            dom.mobileMenuBtn.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
            dom.mobileMenuBtn.innerHTML = isOpen
                ? '<i class="fa-solid fa-xmark"></i>'
                : '<i class="fa-solid fa-bars"></i>';
        });
    }

    // Logout Click
    dom.logoutBtn.addEventListener('click', async () => {
        try {
            closeMobileNav();
            await fetch('/api/auth/logout', { method: 'POST' });
            transitionToLogin();
        } catch (e) {
            console.error('Logout failed:', e);
        }
    });

    // Toggle Column Dropdown
    dom.colSelectorTrigger.addEventListener('click', (e) => {
        e.stopPropagation();
        dom.colSelectorDropdown.classList.toggle('hidden');
    });

    // Hide Dropdown when clicking outside
    document.addEventListener('click', (e) => {
        if (!dom.colSelectorDropdown.classList.contains('hidden') && 
            !dom.colSelectorDropdown.contains(e.target) && 
            e.target !== dom.colSelectorTrigger) {
            dom.colSelectorDropdown.classList.add('hidden');
        }
    });

    // Search input (debounced)
    let searchDebounceTimeout;
    dom.searchPlate.addEventListener('input', () => {
        clearTimeout(searchDebounceTimeout);
        searchDebounceTimeout = setTimeout(() => {
            state.searchQuery = dom.searchPlate.value.trim();
            updateTopVehicleActiveHighlight();
            fetchDetections();
        }, 300); // 300ms delay
    });

    // Top Vehicle Occurrences Timeframe Switcher (30d / 60d / 90d / all)
    if (dom.topVehiclesTimeframes) {
        dom.topVehiclesTimeframes.addEventListener('click', (e) => {
            const btn = e.target.closest('.timeframe-btn');
            if (!btn) return;
            const win = btn.dataset.window;
            if (!win || win === state.topVehiclesWindow) return;
            state.topVehiclesWindow = win;
            dom.topVehiclesTimeframes.querySelectorAll('.timeframe-btn').forEach(b => {
                const isActive = b.dataset.window === win;
                b.classList.toggle('active', isActive);
                b.setAttribute('aria-selected', isActive ? 'true' : 'false');
            });
            fetchTopVehicles(win);
        });
    }

    // Collapse / Expand Top Vehicles Panel
    if (dom.toggleTopVehiclesBtn && dom.topVehiclesBody) {
        dom.toggleTopVehiclesBtn.addEventListener('click', () => {
            state.topVehiclesCollapsed = !state.topVehiclesCollapsed;
            dom.topVehiclesBody.classList.toggle('hidden', state.topVehiclesCollapsed);
            dom.toggleTopVehiclesBtn.setAttribute('aria-expanded', state.topVehiclesCollapsed ? 'false' : 'true');
            dom.toggleTopVehiclesBtn.innerHTML = state.topVehiclesCollapsed
                ? '<i class="fa-solid fa-chevron-down"></i>'
                : '<i class="fa-solid fa-chevron-up"></i>';
        });
    }

    // Clear Plate / Submitter Filter triggered from Top Vehicles or Submissions by User card
    if (dom.clearTopFilterBtn) {
        dom.clearTopFilterBtn.addEventListener('click', () => {
            dom.searchPlate.value = '';
            state.searchQuery = '';
            state.submitterFilter = null;
            updateTopVehicleActiveHighlight();
            updateUserSubmissionActiveHighlight();
            fetchDetections();
        });
    }

    // Admin-Only: Submissions by User Timeframe Switcher (7d / 15d / 30d / 60d / 90d / all)
    if (dom.userSubmissionsTimeframes) {
        dom.userSubmissionsTimeframes.addEventListener('click', (e) => {
            const btn = e.target.closest('.timeframe-btn');
            if (!btn) return;
            const win = btn.dataset.window;
            if (!win || win === state.userSubmissionsWindow) return;
            state.userSubmissionsWindow = win;
            dom.userSubmissionsTimeframes.querySelectorAll('.timeframe-btn').forEach(b => {
                const isActive = b.dataset.window === win;
                b.classList.toggle('active', isActive);
                b.setAttribute('aria-selected', isActive ? 'true' : 'false');
            });
            fetchUserSubmissions(win);
            if (state.submitterFilter) {
                state.submitterFilter.window = win;
                fetchDetections();
            }
        });
    }

    // Collapse / Expand Submissions by User Panel
    if (dom.toggleUserSubmissionsBtn && dom.userSubmissionsBody) {
        dom.toggleUserSubmissionsBtn.addEventListener('click', () => {
            state.userSubmissionsCollapsed = !state.userSubmissionsCollapsed;
            dom.userSubmissionsBody.classList.toggle('hidden', state.userSubmissionsCollapsed);
            dom.toggleUserSubmissionsBtn.setAttribute('aria-expanded', state.userSubmissionsCollapsed ? 'false' : 'true');
            dom.toggleUserSubmissionsBtn.innerHTML = state.userSubmissionsCollapsed
                ? '<i class="fa-solid fa-chevron-down"></i>'
                : '<i class="fa-solid fa-chevron-up"></i>';
        });
    }

    // Refresh Button Click
    dom.refreshBtn.addEventListener('click', () => {
        fetchVehicleTags();
        fetchDetections();
        fetchTopVehicles();
        if (state.user && (state.user.role || '').toUpperCase() === 'ADMIN') {
            fetchUserSubmissions();
        }
    });

    // Vehicle Tag Picker Modal Listeners
    if (dom.tagModalClose) dom.tagModalClose.addEventListener('click', () => closeTagModal());
    if (dom.tagCancelBtn) dom.tagCancelBtn.addEventListener('click', () => closeTagModal());
    if (dom.tagModal) {
        dom.tagModal.addEventListener('click', (e) => {
            if (e.target === dom.tagModal) closeTagModal();
        });
    }
    if (dom.tagSaveBtn) {
        dom.tagSaveBtn.addEventListener('click', () => saveVehicleTagFromModal());
    }
    if (dom.tagRemoveBtn) {
        dom.tagRemoveBtn.addEventListener('click', () => removeVehicleTagFromModal());
    }
    if (dom.tagNotesInput) {
        dom.tagNotesInput.addEventListener('keydown', (e) => {
            if (e.key === 'Enter' && state.activeTagModal.selectedCategory) {
                e.preventDefault();
                saveVehicleTagFromModal();
            }
        });
    }
    if (dom.modalTagBtn) {
        dom.modalTagBtn.addEventListener('click', (e) => {
            e.stopPropagation();
            if (!state.activeImageModalPlate) return;
            openTagModal(state.activeImageModalPlate, dom.modalVehicle ? dom.modalVehicle.innerText : '');
        });
    }

    // Admin Users & Permissions Toggle (Admin only - Tier 3)
    if (dom.usersBtn) {
        dom.usersBtn.addEventListener('click', () => {
            dom.usersPanel.classList.toggle('hidden');
            if (!dom.usersPanel.classList.contains('hidden')) {
                fetchAuthorizedUsers();
            }
        });
    }

    if (dom.closeUsersBtn) {
        dom.closeUsersBtn.addEventListener('click', () => {
            dom.usersPanel.classList.add('hidden');
        });
    }

    if (dom.addUserForm) {
        dom.addUserForm.addEventListener('submit', async (e) => {
            e.preventDefault();
            const email = dom.newUserEmail.value.trim();
            const role = dom.newUserRole.value;
            const telegramId = dom.newUserTelegram ? dom.newUserTelegram.value.trim() : '';
            if (!email) return;
            await saveUserPermission(email, role, telegramId, true);
        });
    }

    // Delete Button Click (Admin / Manager)
    dom.deleteBtn.addEventListener('click', async () => {
        const ids = getSelectedDetectionIds();
        if (ids.length === 0) {
            alert('Please select at least one sighting to delete.');
            return;
        }
        const confirmMsg = `Are you sure you want to delete the ${ids.length} selected record(s) from the database? This action is permanent.`;
        if (!confirm(confirmMsg)) {
            return;
        }

        try {
            const response = await fetch('/api/detections/delete', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ ids })
            });
            const data = await response.json();

            if (response.ok) {
                // Reset master checkbox if checked
                const selectAll = document.getElementById('select-all-checkbox');
                if (selectAll) selectAll.checked = false;
                
                fetchDetections();
                fetchTopVehicles();
                if (state.user && (state.user.role || '').toUpperCase() === 'ADMIN') {
                    fetchUserSubmissions();
                }
            } else {
                alert(data.error || 'Failed to delete records.');
            }
        } catch (e) {
            console.error('Delete API call failed:', e);
            alert('Network error. Failed to reach server.');
        }
    });

    // Export Button Click (Admin & Viewer)
    dom.exportBtn.addEventListener('click', () => {
        const queryParams = new URLSearchParams();
        const selectedIds = getSelectedDetectionIds();
        
        if (selectedIds.length > 0) {
            queryParams.append('ids', selectedIds.join(','));
        } else {
            if (state.searchQuery) {
                queryParams.append('plate', state.searchQuery);
            }
            if (state.submitterFilter && state.submitterFilter.key) {
                queryParams.append('submitted_by', state.submitterFilter.key);
                if (state.submitterFilter.window) {
                    queryParams.append('window', state.submitterFilter.window);
                }
            }
        }
        window.location.href = `/api/detections/export?${queryParams.toString()}`;
    });

    // Image Modal Close
    dom.modalClose.addEventListener('click', () => closeModal());
    dom.imageModal.addEventListener('click', (e) => {
        if (e.target === dom.imageModal) closeModal();
    });
    
    // Close Modal on Escape (prioritize Tag Modal if open above Image Modal)
    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') {
            if (dom.tagModal && dom.tagModal.classList.contains('active')) {
                closeTagModal();
            } else {
                closeModal();
            }
        }
    });

    // Image Zoom Click Toggle
    dom.modalImage.addEventListener('click', (e) => {
        e.stopPropagation(); // Prevent closing the modal
        toggleImageZoom(e);
    });

    // Image Panning on Mouse Move & Touch Move (when zoomed)
    const imgContainer = dom.modalImage.parentElement;
    if (imgContainer) {
        const updatePanOrigin = (clientX, clientY) => {
            if (!dom.modalImage.classList.contains('zoomed')) return;
            const rect = imgContainer.getBoundingClientRect();
            const x = Math.max(0, Math.min(100, ((clientX - rect.left) / rect.width) * 100));
            const y = Math.max(0, Math.min(100, ((clientY - rect.top) / rect.height) * 100));
            dom.modalImage.style.transformOrigin = `${x}% ${y}%`;
        };

        imgContainer.addEventListener('mousemove', (e) => {
            updatePanOrigin(e.clientX, e.clientY);
        });

        imgContainer.addEventListener('touchmove', (e) => {
            if (dom.modalImage.classList.contains('zoomed') && e.touches.length === 1) {
                e.preventDefault();
                updatePanOrigin(e.touches[0].clientX, e.touches[0].clientY);
            }
        }, { passive: false });
    }
}

function showLoginError(message) {
    dom.errorText.innerText = message;
    dom.loginError.classList.remove('hidden');
}

function transitionToDashboard(user) {
    state.user = user;
    dom.usernameDisplay.innerText = user.username;
    
    // Set role badge styles (canonical roles: COMMITTEE / MANAGER / ADMIN)
    const userRole = (user.role || 'COMMITTEE').toUpperCase();
    dom.userBadge.innerText = userRole;
    dom.userBadge.className = `role-badge ${userRole.toLowerCase()}`;
    
    // Toggle delete button visibility based on role (MANAGER & ADMIN)
    if (userRole === 'ADMIN' || userRole === 'MANAGER') {
        dom.deleteBtn.classList.remove('hidden');
    } else {
        dom.deleteBtn.classList.add('hidden');
    }

    // Toggle Users & Permissions button and Admin-Only Submissions panel based on role (ADMIN only)
    if (dom.usersBtn) {
        if (userRole === 'ADMIN') {
            dom.usersBtn.classList.remove('hidden');
        } else {
            dom.usersBtn.classList.add('hidden');
            if (dom.usersPanel) dom.usersPanel.classList.add('hidden');
        }
    }
    if (dom.userSubmissionsSection) {
        if (userRole === 'ADMIN') {
            dom.userSubmissionsSection.classList.remove('hidden');
        } else {
            dom.userSubmissionsSection.classList.add('hidden');
            state.userSubmissionsData = null;
        }
    }
    
    dom.loginView.classList.remove('active');
    dom.dashboardView.classList.add('active');

    fetchVehicleTags();
    fetchDetections();
    fetchTopVehicles();
    if (userRole === 'ADMIN') {
        fetchUserSubmissions();
    }
}

function transitionToLogin() {
    state.user = null;
    state.detections = [];
    state.originalDetections = [];
    state.topVehiclesData = null;
    state.userSubmissionsData = null;
    state.submitterFilter = null;
    state.tagsByPlate = {};
    state.sortBy = null;
    state.sortOrder = 'none';
    closeTagModal();
    dom.deleteBtn.classList.add('hidden');
    if (dom.usersBtn) dom.usersBtn.classList.add('hidden');
    if (dom.usersPanel) dom.usersPanel.classList.add('hidden');
    if (dom.userSubmissionsSection) dom.userSubmissionsSection.classList.add('hidden');
    dom.dashboardView.classList.remove('active');
    dom.loginView.classList.add('active');
    closeMobileNav();
    if (gsiInitialized) {
        lastRenderedGoogleBtnWidth = 0;
        requestAnimationFrame(renderResponsiveGoogleButton);
    }
}

// --- ADMIN USER & PERMISSION MANAGEMENT (TIER 3) ---

function showUserMgmtFeedback(text, isError = false) {
    if (!dom.userMgmtMsg) return;
    dom.userMgmtMsg.innerText = text;
    dom.userMgmtMsg.className = `user-mgmt-msg ${isError ? 'error' : 'success'}`;
    dom.userMgmtMsg.classList.remove('hidden');
    setTimeout(() => {
        dom.userMgmtMsg.classList.add('hidden');
    }, 4000);
}

async function fetchAuthorizedUsers() {
    if (!state.user || (state.user.role || '').toUpperCase() !== 'ADMIN') return;
    try {
        const res = await fetch('/api/users');
        if (!res.ok) throw new Error('Failed to load users');
        const users = await res.json();
        renderAuthorizedUsers(users);
    } catch (e) {
        console.error('Error fetching users:', e);
        if (dom.usersTableBody) {
            dom.usersTableBody.innerHTML = `<tr><td colspan="4" class="text-center" style="color: var(--color-danger);">Failed to load user list.</td></tr>`;
        }
    }
}

function renderAuthorizedUsers(users) {
    if (!dom.usersTableBody) return;
    if (!users || users.length === 0) {
        dom.usersTableBody.innerHTML = `<tr><td colspan="5" class="text-center">No authorized users found.</td></tr>`;
        return;
    }

    const currentEmail = (state.user && state.user.username || '').toLowerCase();
    let html = '';
    users.forEach(u => {
        const isSelf = u.email.toLowerCase() === currentEmail;
        const tgVal = u.telegram_id || '';
        html += `
            <tr>
                <td>
                    <strong>${u.email}</strong>
                    ${isSelf ? '<span class="role-badge admin" style="margin-left:8px;">You</span>' : ''}
                </td>
                <td>
                    <select class="role-select role-select-inline" onchange="saveUserPermission('${u.email}', this.value, null, false)" ${isSelf ? 'disabled title="You cannot demote your own active Admin account"' : ''}>
                        <option value="COMMITTEE" ${(u.role || '').toUpperCase() === 'COMMITTEE' ? 'selected' : ''}>COMMITTEE</option>
                        <option value="MANAGER" ${(u.role || '').toUpperCase() === 'MANAGER' ? 'selected' : ''}>MANAGER</option>
                        <option value="ADMIN" ${(u.role || '').toUpperCase() === 'ADMIN' ? 'selected' : ''}>ADMIN</option>
                    </select>
                </td>
                <td>
                    <div class="tg-inline-group">
                        <input
                            type="text"
                            class="tg-inline-input"
                            value="${tgVal}"
                            placeholder="Not linked"
                            inputmode="numeric"
                            onkeydown="if(event.key==='Enter'){event.preventDefault(); this.blur();}"
                            onchange="saveUserPermission('${u.email}', '${u.role}', this.value.trim(), false)"
                        >
                    </div>
                </td>
                <td>${u.added_at || '---'}</td>
                <td class="text-right">
                    ${isSelf ? '<span style="color: var(--color-text-dim); font-size: 0.8rem;">Active Admin</span>' : `
                        <button class="btn btn-danger btn-sm" onclick="removeAuthorizedUser('${u.email}')">
                            <i class="fa-solid fa-user-minus"></i> <span>Remove</span>
                        </button>
                    `}
                </td>
            </tr>
        `;
    });
    dom.usersTableBody.innerHTML = html;
}

async function saveUserPermission(email, role, telegramId = null, clearInput = false) {
    try {
        const payload = { email, role };
        if (telegramId !== null && telegramId !== undefined) {
            payload.telegram_id = telegramId;
        }
        const res = await fetch('/api/users', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
        const data = await res.json();
        if (res.ok) {
            if (clearInput) {
                if (dom.newUserEmail) dom.newUserEmail.value = '';
                if (dom.newUserTelegram) dom.newUserTelegram.value = '';
            }
            showUserMgmtFeedback(data.message || 'User permissions updated.', false);
            if (data.users) renderAuthorizedUsers(data.users);
            else fetchAuthorizedUsers();
        } else {
            showUserMgmtFeedback(data.error || 'Failed to update user.', true);
            fetchAuthorizedUsers();
        }
    } catch (e) {
        showUserMgmtFeedback('Network error updating user permissions.', true);
    }
}

async function removeAuthorizedUser(email) {
    if (!confirm(`Remove dashboard access for ${email}?`)) return;
    try {
        const res = await fetch('/api/users', {
            method: 'DELETE',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ email })
        });
        const data = await res.json();
        if (res.ok) {
            showUserMgmtFeedback(data.message || `Removed ${email}`, false);
            if (data.users) renderAuthorizedUsers(data.users);
            else fetchAuthorizedUsers();
        } else {
            showUserMgmtFeedback(data.error || 'Failed to remove user.', true);
        }
    } catch (e) {
        showUserMgmtFeedback('Network error removing user.', true);
    }
}

// --- COLUMN SELECTOR LOGIC ---

function initColumnCheckboxes() {
    const checkboxes = dom.checkboxGroup.querySelectorAll('input[type="checkbox"]');
    checkboxes.forEach(cb => {
        // Set checked status based on initial state
        cb.checked = state.visibleColumns.includes(cb.value);
        
        // Listen for checkbox updates
        cb.addEventListener('change', () => {
            const checkedValues = [];
            checkboxes.forEach(c => {
                if (c.checked) checkedValues.push(c.value);
            });
            state.visibleColumns = checkedValues;
            
            // Re-render table structure and fetch filtered data
            renderTableHeaders();
            fetchDetections();
        });
    });
    renderTableHeaders();
}

function renderTableHeaders() {
    // Table always has a checkbox and "Thumbnail" as the first columns
    let html = '<th><input type="checkbox" id="select-all-checkbox"></th><th>Thumbnail</th>';
    state.visibleColumns.forEach(col => {
        const label = columnLabels[col] || col;
        let iconHtml = '<i class="fa-solid fa-sort sort-icon-disabled"></i>';
        
        if (state.sortBy === col) {
            if (state.sortOrder === 'asc') {
                iconHtml = '<i class="fa-solid fa-sort-up sort-icon-active"></i>';
            } else if (state.sortOrder === 'desc') {
                iconHtml = '<i class="fa-solid fa-sort-down sort-icon-active"></i>';
            }
        }
        
        html += `<th class="sortable-header" data-column="${col}">${label} ${iconHtml}</th>`;
    });
    dom.tableHeaders.innerHTML = html;
    
    // Bind event listener to the newly rendered select-all checkbox
    const selectAll = document.getElementById('select-all-checkbox');
    if (selectAll) {
        selectAll.checked = false;
        selectAll.addEventListener('change', (e) => {
            const checkboxes = dom.tableBody.querySelectorAll('.row-checkbox');
            checkboxes.forEach(cb => {
                cb.checked = e.target.checked;
            });
            if (dom.mobileCardsContainer) {
                dom.mobileCardsContainer.querySelectorAll('.mobile-row-checkbox').forEach(cb => {
                    cb.checked = e.target.checked;
                });
            }
        });
    }

    // Bind column sort click handlers
    const headers = dom.tableHeaders.querySelectorAll('.sortable-header');
    headers.forEach(header => {
        header.addEventListener('click', () => {
            const col = header.dataset.column;
            handleSortClick(col);
        });
    });
}

function handleSortClick(col) {
    if (state.sortBy === col) {
        if (state.sortOrder === 'none') {
            state.sortOrder = 'asc';
        } else if (state.sortOrder === 'asc') {
            state.sortOrder = 'desc';
        } else {
            state.sortOrder = 'none';
            state.sortBy = null;
        }
    } else {
        state.sortBy = col;
        state.sortOrder = 'asc';
    }
    
    sortDetections();
    renderTableHeaders();
    renderTableBody();
}

function sortDetections() {
    if (!state.sortBy || state.sortOrder === 'none') {
        state.detections = [...state.originalDetections];
        return;
    }

    const col = state.sortBy;
    const isAsc = state.sortOrder === 'asc';

    state.detections.sort((a, b) => {
        // Special case: Sighting Date (sort time in same direction if date is equal)
        if (col === 'detection_date') {
            const dateA = a.detection_date || '';
            const dateB = b.detection_date || '';
            if (dateA !== dateB) {
                return isAsc ? dateA.localeCompare(dateB) : dateB.localeCompare(dateA);
            }
            const timeA = a.detection_time || '';
            const timeB = b.detection_time || '';
            return isAsc ? timeA.localeCompare(timeB) : timeB.localeCompare(timeA);
        }

        // Special case: Sighting Time (sort date in same direction if time is equal)
        if (col === 'detection_time') {
            const timeA = a.detection_time || '';
            const timeB = b.detection_time || '';
            if (timeA !== timeB) {
                return isAsc ? timeA.localeCompare(timeB) : timeB.localeCompare(timeA);
            }
            const dateA = a.detection_date || '';
            const dateB = b.detection_date || '';
            return isAsc ? dateA.localeCompare(dateB) : dateB.localeCompare(dateA);
        }

        // Default sorting for other columns
        let valA = a[col];
        let valB = b[col];

        // Handle numeric sorting for confidence
        if (col === 'confidence') {
            const numA = valA !== null && valA !== undefined ? parseFloat(valA) : -1;
            const numB = valB !== null && valB !== undefined ? parseFloat(valB) : -1;
            return isAsc ? numA - numB : numB - numA;
        }

        // Fallback to string sorting
        const strA = (valA !== null && valA !== undefined ? valA : '').toString().toLowerCase();
        const strB = (valB !== null && valB !== undefined ? valB : '').toString().toLowerCase();
        return isAsc ? strA.localeCompare(strB) : strB.localeCompare(strA);
    });
}

// --- TOP VEHICLE OCCURRENCES ANALYTICS (30d / 60d / 90d / ALL) ---

function escapeHtml(value) {
    return String(value ?? '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

function capitalizeWord(value) {
    const str = String(value || '').trim();
    if (!str) return '';
    return str.charAt(0).toUpperCase() + str.slice(1);
}

// --- VEHICLE TAGGING & WATCHLIST PICKER (MANAGER & ADMIN) ---

function normalizePlateKey(plate) {
    return String(plate || '').replace(/\s+/g, '').toUpperCase();
}

function canManageTags() {
    if (!state.user) return false;
    const role = (state.user.role || '').toUpperCase();
    return role === 'ADMIN' || role === 'MANAGER';
}

function getVehicleTagForPlate(plate) {
    const key = normalizePlateKey(plate);
    return key ? (state.tagsByPlate[key] || null) : null;
}

function renderTagPillHtml(category, notes = '', alertOnSighting = 0) {
    if (!category) return '';
    const cat = String(category).toUpperCase();
    const catClass = `tag-${cat.toLowerCase().replace(/[^a-z0-9_]/g, '')}`;
    const catLabel = cat.replace(/_/g, ' ');
    const alertIcon = alertOnSighting ? '<i class="fa-solid fa-bell" aria-hidden="true"></i> ' : '';
    const titleText = notes ? `${catLabel}: ${notes}` : catLabel;
    return `<span class="vehicle-tag-pill ${catClass}" title="${escapeHtml(titleText)}">${alertIcon}${escapeHtml(catLabel)}</span>`;
}

let toastDismissTimer = null;
function showAlprToast(message, isError = false) {
    if (!dom.alprToast) return;
    dom.alprToast.textContent = message;
    dom.alprToast.className = `alpr-toast ${isError ? 'toast-error' : 'toast-success'}`;
    dom.alprToast.classList.remove('hidden');
    clearTimeout(toastDismissTimer);
    toastDismissTimer = setTimeout(() => {
        dom.alprToast.classList.add('hidden');
    }, 3600);
}

async function fetchVehicleTags() {
    if (!state.user) return;
    try {
        const res = await fetch('/api/tags');
        if (!res.ok) return;
        const tags = await res.json();
        const map = {};
        if (Array.isArray(tags)) {
            tags.forEach(t => {
                const key = normalizePlateKey(t.plate_number);
                if (key) map[key] = t;
            });
        }
        state.tagsByPlate = map;
        if (state.detections.length > 0) {
            renderTableBody();
        }
        if (state.activeImageModalPlate) {
            updateImageModalTagUI(state.activeImageModalPlate);
        }
    } catch (e) {
        console.error('Failed to load vehicle tags:', e);
    }
}

function showTagModalFeedback(text, isError = false) {
    if (!dom.tagModalFeedback) return;
    if (!text) {
        dom.tagModalFeedback.textContent = '';
        dom.tagModalFeedback.classList.add('hidden');
        return;
    }
    dom.tagModalFeedback.textContent = text;
    dom.tagModalFeedback.className = `tag-modal-feedback ${isError ? 'error' : 'success'}`;
    dom.tagModalFeedback.classList.remove('hidden');
}

function renderTagPickerOptions(selectedCategory) {
    if (!dom.tagOptionsList) return;
    const html = VEHICLE_TAG_OPTIONS.map(opt => {
        const isSelected = selectedCategory === opt.category;
        const catClass = `tag-${opt.category.toLowerCase()}`;
        const alertBadge = opt.autoAlert
            ? `<span class="tag-alert-chip"><i class="fa-solid fa-bell"></i> Telegram Alert</span>`
            : '';
        return `
            <button type="button"
                class="tag-option-card ${catClass} ${isSelected ? 'selected' : ''}"
                data-category="${opt.category}"
                role="radio"
                aria-checked="${isSelected ? 'true' : 'false'}">
                <span class="tag-option-icon"><i class="fa-solid ${opt.icon}"></i></span>
                <span class="tag-option-content">
                    <span class="tag-option-header">
                        <span class="tag-option-label">${escapeHtml(opt.label)}</span>
                        ${alertBadge}
                    </span>
                    <span class="tag-option-desc">${escapeHtml(opt.description)}</span>
                </span>
                <span class="tag-option-check" aria-hidden="true">
                    <i class="fa-solid ${isSelected ? 'fa-circle-check' : 'fa-regular fa-circle'}"></i>
                </span>
            </button>
        `;
    }).join('');

    dom.tagOptionsList.innerHTML = html;
    dom.tagOptionsList.querySelectorAll('.tag-option-card').forEach(btn => {
        btn.addEventListener('click', () => {
            const cat = btn.dataset.category || '';
            state.activeTagModal.selectedCategory = cat;
            renderTagPickerOptions(cat);
            updateTagSaveButtonState();
            showTagModalFeedback('');
        });
    });
}

function updateTagSaveButtonState() {
    if (!dom.tagSaveBtn) return;
    const selected = state.activeTagModal.selectedCategory;
    if (!selected) {
        dom.tagSaveBtn.disabled = true;
        dom.tagSaveBtn.innerHTML = '<i class="fa-solid fa-check"></i> <span>Select a Tag</span>';
        return;
    }
    const opt = VEHICLE_TAG_OPTIONS.find(o => o.category === selected);
    const label = opt ? opt.label : selected;
    dom.tagSaveBtn.disabled = false;
    dom.tagSaveBtn.innerHTML = `<i class="fa-solid fa-check"></i> <span>Save as ${escapeHtml(label)}</span>`;
}

function openTagModal(plate, specsText = '') {
    if (!canManageTags() || !dom.tagModal) return;
    const cleanPlate = String(plate || '').trim().toUpperCase();
    if (!cleanPlate) return;

    const existing = getVehicleTagForPlate(cleanPlate);
    const existingCat = existing && existing.category ? String(existing.category).toUpperCase() : '';
    const existingNotes = existing && existing.notes ? String(existing.notes) : '';

    state.activeTagModal = {
        plate: cleanPlate,
        specs: specsText && specsText !== '---' ? specsText : '',
        selectedCategory: existingCat,
        existingCategory: existingCat,
        existingNotes: existingNotes
    };

    if (dom.tagModalPlate) dom.tagModalPlate.textContent = cleanPlate;
    if (dom.tagModalSpecs) {
        dom.tagModalSpecs.textContent = state.activeTagModal.specs;
        dom.tagModalSpecs.classList.toggle('hidden', !state.activeTagModal.specs);
    }
    if (dom.tagNotesInput) dom.tagNotesInput.value = existingNotes;
    if (dom.tagRemoveBtn) dom.tagRemoveBtn.classList.toggle('hidden', !existingCat);

    showTagModalFeedback('');
    renderTagPickerOptions(existingCat);
    updateTagSaveButtonState();
    dom.tagModal.classList.add('active');
}

function closeTagModal() {
    if (!dom.tagModal) return;
    dom.tagModal.classList.remove('active');
    showTagModalFeedback('');
}

async function saveVehicleTagFromModal() {
    const { plate, selectedCategory } = state.activeTagModal;
    if (!plate || !selectedCategory) {
        showTagModalFeedback('Please choose a tag category first.', true);
        return;
    }
    const notes = dom.tagNotesInput ? dom.tagNotesInput.value.trim() : '';
    const opt = VEHICLE_TAG_OPTIONS.find(o => o.category === selectedCategory);
    const alertOnSighting = Boolean(opt && opt.autoAlert);

    if (dom.tagSaveBtn) dom.tagSaveBtn.disabled = true;
    try {
        const res = await fetch('/api/tags', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                plate_number: plate,
                category: selectedCategory,
                notes: notes,
                alert_on_sighting: alertOnSighting
            })
        });
        const data = await res.json();
        if (!res.ok) {
            showTagModalFeedback(data.error || 'Failed to save vehicle tag.', true);
            updateTagSaveButtonState();
            return;
        }
        const saved = data.tag || {
            plate_number: plate,
            category: selectedCategory,
            notes: notes,
            alert_on_sighting: alertOnSighting ? 1 : 0
        };
        const key = normalizePlateKey(plate);
        state.tagsByPlate[key] = saved;
        // Sync local detections cache immediately
        [state.originalDetections, state.detections].forEach(list => {
            list.forEach(d => {
                if (normalizePlateKey(d.plate_number) === key) {
                    d.tag_category = saved.category;
                    d.tag_notes = saved.notes || '';
                    d.alert_on_sighting = saved.alert_on_sighting || 0;
                }
            });
        });

        closeTagModal();
        renderTableBody();
        if (state.activeImageModalPlate && normalizePlateKey(state.activeImageModalPlate) === key) {
            updateImageModalTagUI(state.activeImageModalPlate);
        }
        fetchTopVehicles();

        const alertSuffix = saved.alert_on_sighting ? ' · Telegram alerts active' : '';
        showAlprToast(`Tagged ${plate} as ${saved.category.replace(/_/g, ' ')}${alertSuffix}`);
    } catch (e) {
        console.error('Error saving vehicle tag:', e);
        showTagModalFeedback('Network error saving tag. Please try again.', true);
        updateTagSaveButtonState();
    }
}

async function removeVehicleTagFromModal() {
    const { plate } = state.activeTagModal;
    if (!plate) return;
    if (dom.tagRemoveBtn) dom.tagRemoveBtn.disabled = true;
    try {
        const res = await fetch(`/api/tags?plate_number=${encodeURIComponent(plate)}`, {
            method: 'DELETE'
        });
        const data = await res.json();
        if (!res.ok) {
            showTagModalFeedback(data.error || 'Failed to remove vehicle tag.', true);
            return;
        }
        const key = normalizePlateKey(plate);
        delete state.tagsByPlate[key];
        [state.originalDetections, state.detections].forEach(list => {
            list.forEach(d => {
                if (normalizePlateKey(d.plate_number) === key) {
                    d.tag_category = null;
                    d.tag_notes = '';
                    d.alert_on_sighting = 0;
                }
            });
        });

        closeTagModal();
        renderTableBody();
        if (state.activeImageModalPlate && normalizePlateKey(state.activeImageModalPlate) === key) {
            updateImageModalTagUI(state.activeImageModalPlate);
        }
        fetchTopVehicles();
        showAlprToast(`Removed tag from ${plate}`);
    } catch (e) {
        console.error('Error removing vehicle tag:', e);
        showTagModalFeedback('Network error removing tag. Please try again.', true);
    } finally {
        if (dom.tagRemoveBtn) dom.tagRemoveBtn.disabled = false;
    }
}

function updateImageModalTagUI(plate) {
    if (!dom.modalTagDisplay) return;
    const tag = getVehicleTagForPlate(plate);
    if (tag && tag.category) {
        const pill = renderTagPillHtml(tag.category, tag.notes || '', tag.alert_on_sighting || 0);
        const notesHtml = tag.notes ? `<span class="modal-tag-notes">${escapeHtml(tag.notes)}</span>` : '';
        dom.modalTagDisplay.innerHTML = `${pill}${notesHtml}`;
    } else {
        dom.modalTagDisplay.innerHTML = `<span class="tag-untagged-label">Untagged</span>`;
    }
    if (dom.modalTagBtn) {
        if (canManageTags()) {
            dom.modalTagBtn.classList.remove('hidden');
            dom.modalTagBtn.innerHTML = tag && tag.category
                ? '<i class="fa-solid fa-tag"></i> <span>Edit Tag</span>'
                : '<i class="fa-solid fa-tag"></i> <span>Tag Vehicle</span>';
        } else {
            dom.modalTagBtn.classList.add('hidden');
        }
    }
}

async function fetchTopVehicles(windowKey = state.topVehiclesWindow) {
    if (!state.user || !dom.topVehiclesList) return;
    const targetWindow = windowKey || '30d';

    try {
        dom.topVehiclesList.innerHTML = `<div class="top-vehicles-empty">Loading occurrence rankings...</div>`;
        const res = await fetch(`/api/analytics/top-vehicles?window=${encodeURIComponent(targetWindow)}&limit=10`);
        if (!res.ok) {
            if (res.status === 401) {
                transitionToLogin();
                return;
            }
            throw new Error('Failed to load top vehicle occurrences');
        }
        const data = await res.json();
        // Ignore stale response if user switched tab mid-request
        if (targetWindow !== state.topVehiclesWindow) return;
        state.topVehiclesData = data;
        renderTopVehicles();
    } catch (e) {
        console.error('Failed to load top vehicles:', e);
        if (dom.topVehiclesSummary) {
            dom.topVehiclesSummary.textContent = 'Unable to load occurrence summary.';
        }
        dom.topVehiclesList.innerHTML = `<div class="top-vehicles-empty top-vehicles-error"><i class="fa-solid fa-circle-xmark"></i> Failed to load top vehicle occurrences.</div>`;
    }
}

function renderTopVehicles() {
    if (!dom.topVehiclesList) return;
    const data = state.topVehiclesData;
    const winLabel = TOP_WINDOW_LABELS[state.topVehiclesWindow] || 'Selected period';

    if (!data) {
        dom.topVehiclesList.innerHTML = `<div class="top-vehicles-empty">No occurrence data available.</div>`;
        return;
    }

    const totalSightings = Number(data.total_sightings || 0);
    const featuredVehicles = Number(data.featured_vehicles ?? (Array.isArray(data.vehicles) ? data.vehicles.length : 0));
    const minVisits = Number(data.min_visits || 2);
    const visitHours = Number(data.visit_window_hours || 12);
    const vehicles = Array.isArray(data.vehicles) ? data.vehicles : [];

    if (dom.topVehiclesSummary) {
        const sightingWord = totalSightings === 1 ? 'sighting' : 'sightings';
        const vehicleWord = featuredVehicles === 1 ? 'repeat vehicle' : 'repeat vehicles';
        dom.topVehiclesSummary.textContent = `${featuredVehicles} ${vehicleWord} (${minVisits}+ visits, ${visitHours}h rule) · ${totalSightings} ${sightingWord} · ${winLabel}`;
    }

    if (vehicles.length === 0) {
        dom.topVehiclesList.innerHTML = `<div class="top-vehicles-empty">No vehicles with ${minVisits}+ visits (${visitHours}h rule) recorded for ${escapeHtml(winLabel.toLowerCase())}.</div>`;
        updateTopVehicleActiveHighlight();
        return;
    }

    const maxVisits = Math.max(...vehicles.map(v => Number(v.visit_count ?? v.sighting_count ?? 0)), 1);
    const currentFilterNorm = (state.searchQuery || '').replace(/\s+/g, '').toUpperCase();

    let html = '';
    vehicles.forEach((v, idx) => {
        const rank = v.rank || (idx + 1);
        const rankClass = rank === 1 ? 'rank-1' : 'rank-default';
        const visits = Number(v.visit_count ?? v.sighting_count ?? 0);
        const sightings = Number(v.sighting_count || 0);
        const daysCount = Number(v.distinct_days || 0);
        const barPct = Math.max(8, Math.round((visits / maxVisits) * 100));
        const plateRaw = v.plate_number || 'UNKNOWN';
        const plateEsc = escapeHtml(plateRaw);
        const plateNorm = plateRaw.replace(/\s+/g, '').toUpperCase();
        const isActiveFilter = currentFilterNorm && currentFilterNorm === plateNorm;
        const isBylawReview = Boolean(v.bylaw_50_review);
        const bylawReasonEsc = escapeHtml(v.bylaw_50_reason || 'Flagged for By-Law 50 visitor parking review');

        const specsParts = [
            capitalizeWord(v.vehicle_color),
            capitalizeWord(v.vehicle_make),
            capitalizeWord(v.vehicle_model)
        ].filter(Boolean);
        const specsText = specsParts.length > 0 ? specsParts.join(' ') : 'Vehicle details unavailable';
        const specsEsc = escapeHtml(specsText);
        const lastSeenEsc = escapeHtml(v.last_seen || '---');

        // At most ONE status pill per card: manual tag takes precedence, else By-Law 50 Review
        const cachedTag = getVehicleTagForPlate(plateRaw);
        const effCategory = v.tag_category || (cachedTag ? cachedTag.category : null);
        const effNotes = v.tag_notes || (cachedTag ? cachedTag.notes : '') || '';
        const effAlert = v.alert_on_sighting ?? (cachedTag ? cachedTag.alert_on_sighting : 0);

        let statusPillHtml = '';
        if (effCategory) {
            statusPillHtml = renderTagPillHtml(effCategory, effNotes, effAlert);
        } else if (isBylawReview) {
            statusPillHtml = `<span class="bylaw-review-pill" title="${bylawReasonEsc}"><i class="fa-solid fa-scale-balanced"></i> By-Law 50 Review</span>`;
        }

        const tagBtnHtml = canManageTags()
            ? `<button type="button" class="card-tag-btn ${effCategory ? 'has-tag' : ''}" data-plate="${plateEsc}" data-specs="${specsEsc}" aria-label="${effCategory ? 'Edit tag' : 'Tag vehicle'} ${plateEsc}" title="${effCategory ? 'Change or remove vehicle tag' : 'Tag or watchlist this vehicle'}">
                    <i class="fa-solid fa-tag"></i> <span>${effCategory ? 'Edit Tag' : 'Tag'}</span>
               </button>`
            : '';

        const safeFileId = v.latest_file_id ? encodeURIComponent(v.latest_file_id) : '';
        const thumbHtml = v.latest_file_id
            ? `<div class="vehicle-thumbnail top-vehicle-thumb"><img src="/api/media/thumbnail/${safeFileId}" alt="Vehicle ${plateEsc}" loading="lazy"></div>`
            : `<div class="vehicle-thumbnail top-vehicle-thumb no-image"><i class="fa-solid fa-car"></i></div>`;

        const visitLabel = visits === 1 ? 'visit' : 'visits';
        const sightingLabel = sightings === 1 ? '1 sighting' : `${sightings} sightings`;
        const daysLabel = daysCount === 1 ? '1 day' : `${daysCount} days`;

        html += `
            <article class="top-vehicle-card ${isActiveFilter ? 'active-filter' : ''}" data-plate="${plateEsc}" role="button" tabindex="0" aria-pressed="${isActiveFilter ? 'true' : 'false'}" title="Tap or click to filter the full sightings list for ${plateEsc}">
                <div class="top-vehicle-main">
                    <span class="rank-badge ${rankClass}">#${rank}</span>
                    ${thumbHtml}
                    <div class="top-vehicle-info">
                        <div class="top-vehicle-plate-row">
                            <span class="plate-badge">${plateEsc}</span>
                            ${statusPillHtml}
                        </div>
                        <div class="top-vehicle-specs">${specsEsc}</div>
                        <div class="top-vehicle-meta">
                            <span><i class="fa-regular fa-clock"></i> Last: ${lastSeenEsc}</span>
                            <span><i class="fa-solid fa-camera"></i> ${sightingLabel}</span>
                            <span><i class="fa-regular fa-calendar-days"></i> ${daysLabel}</span>
                        </div>
                    </div>
                    <div class="top-vehicle-side">
                        <div class="top-vehicle-count">
                            <span class="occurrence-number">${visits}</span>
                            <span class="occurrence-label">${visitLabel}</span>
                        </div>
                        ${tagBtnHtml}
                    </div>
                </div>
                <div class="occurrence-bar-track" aria-hidden="true">
                    <div class="occurrence-bar-fill" style="width: ${barPct}%;"></div>
                </div>
            </article>
        `;
    });

    dom.topVehiclesList.innerHTML = html;

    // Bind dedicated Tag button clicks (stop propagation so card filter isn't toggled)
    dom.topVehiclesList.querySelectorAll('.card-tag-btn').forEach(btn => {
        btn.addEventListener('click', (e) => {
            e.stopPropagation();
            openTagModal(btn.dataset.plate || '', btn.dataset.specs || '');
        });
        btn.addEventListener('keydown', (e) => {
            if (e.key === 'Enter' || e.key === ' ') {
                e.stopPropagation();
            }
        });
    });

    // Clicking or tapping anywhere else on a vehicle card filters the full sightings list to that car
    dom.topVehiclesList.querySelectorAll('.top-vehicle-card').forEach(card => {
        const triggerFilter = () => {
            const plate = card.dataset.plate || '';
            filterByTopVehiclePlate(plate);
        };
        card.addEventListener('click', (e) => {
            if (e.target.closest('.card-tag-btn')) return;
            triggerFilter();
        });
        card.addEventListener('keydown', (e) => {
            if (e.target.closest('.card-tag-btn')) return;
            if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                triggerFilter();
            }
        });
    });

    updateTopVehicleActiveHighlight();
}

// --- ADMIN-ONLY: SUBMISSIONS PER USER ANALYTICS (7d / 15d / 30d / 60d / 90d / ALL) ---

async function fetchUserSubmissions(windowKey = state.userSubmissionsWindow) {
    if (!state.user || (state.user.role || '').toUpperCase() !== 'ADMIN' || !dom.userSubmissionsList) return;
    const targetWindow = windowKey || '30d';

    try {
        dom.userSubmissionsList.innerHTML = `<div class="top-vehicles-empty">Loading submission activity...</div>`;
        if (dom.userSubmissionsLegacyNote) dom.userSubmissionsLegacyNote.classList.add('hidden');

        const res = await fetch(`/api/analytics/user-submissions?window=${encodeURIComponent(targetWindow)}`);
        if (!res.ok) {
            if (res.status === 401) {
                transitionToLogin();
                return;
            }
            if (res.status === 403) {
                if (dom.userSubmissionsSection) dom.userSubmissionsSection.classList.add('hidden');
                return;
            }
            throw new Error('Failed to load user submission analytics');
        }
        const data = await res.json();
        if (targetWindow !== state.userSubmissionsWindow) return;
        state.userSubmissionsData = data;
        renderUserSubmissions();
    } catch (e) {
        console.error('Failed to load user submissions:', e);
        if (dom.userSubmissionsSummary) {
            dom.userSubmissionsSummary.textContent = 'Unable to load submission summary.';
        }
        dom.userSubmissionsList.innerHTML = `<div class="top-vehicles-empty top-vehicles-error"><i class="fa-solid fa-circle-xmark"></i> Failed to load user submissions.</div>`;
    }
}

function renderUserSubmissions() {
    if (!dom.userSubmissionsList) return;
    const data = state.userSubmissionsData;
    const winLabel = TOP_WINDOW_LABELS[state.userSubmissionsWindow] || 'Selected period';

    if (!data) {
        dom.userSubmissionsList.innerHTML = `<div class="top-vehicles-empty">No submission data available.</div>`;
        return;
    }

    const totalSubs = Number(data.total_submissions || 0);
    const attributedSubs = Number(data.attributed_submissions || 0);
    const unattributedSubs = Number(data.unattributed_submissions || 0);
    const activeSubmitters = Number(data.active_submitters || 0);
    const users = Array.isArray(data.users) ? data.users : [];

    if (dom.userSubmissionsSummary) {
        const subWord = totalSubs === 1 ? 'submission' : 'submissions';
        const userWord = activeSubmitters === 1 ? 'active user' : 'active users';
        dom.userSubmissionsSummary.textContent = `${activeSubmitters} ${userWord} · ${totalSubs} ${subWord} · ${winLabel}`;
    }

    if (users.length === 0) {
        const emptyText = unattributedSubs > 0
            ? `${unattributedSubs} historical sighting${unattributedSubs === 1 ? '' : 's'} recorded before per-user tracking was enabled (${winLabel.toLowerCase()}). New Telegram submissions will appear per user automatically.`
            : `No submissions recorded for ${winLabel.toLowerCase()}.`;
        dom.userSubmissionsList.innerHTML = `<div class="top-vehicles-empty">${escapeHtml(emptyText)}</div>`;
        if (dom.userSubmissionsLegacyNote) dom.userSubmissionsLegacyNote.classList.add('hidden');
        return;
    }

    const maxSubs = Math.max(...users.map(u => Number(u.submission_count || 0)), 1);
    let html = '';

    users.forEach((u, idx) => {
        const rank = u.rank || (idx + 1);
        const rankClass = rank === 1 ? 'rank-1' : 'rank-default';
        const count = Number(u.submission_count || 0);
        const sharePct = Number(u.share_pct || 0);
        const uniquePlates = Number(u.unique_plates || 0);
        const activeDays = Number(u.active_days || 0);
        const barPct = Math.max(8, Math.round((count / maxSubs) * 100));

        const nameEsc = escapeHtml(u.display_name || 'Unknown User');
        const filterKeyRaw = u.email || u.telegram_id || u.display_name || '';
        const filterKeyEsc = escapeHtml(filterKeyRaw);
        const isActiveSub = Boolean(
            state.submitterFilter &&
            state.submitterFilter.key &&
            state.submitterFilter.key.toLowerCase() === filterKeyRaw.toLowerCase()
        );
        const roleRaw = (u.role || 'UNLINKED').toUpperCase();
        const roleClass = ['ADMIN', 'MANAGER', 'COMMITTEE'].includes(roleRaw) ? roleRaw.toLowerCase() : 'unlinked';
        const subLabel = count === 1 ? 'submission' : 'submissions';
        const platesLabel = uniquePlates === 1 ? '1 plate' : `${uniquePlates} plates`;
        const daysLabel = activeDays === 1 ? '1 day' : `${activeDays} days`;
        const lastEsc = escapeHtml(u.last_submission || '---');
        const tgSubtext = u.telegram_name && u.email ? `<span class="user-sub-handle">${escapeHtml(u.telegram_name)}</span>` : '';

        html += `
            <article class="user-submission-card ${isActiveSub ? 'active-filter' : ''}"
                data-submitter-key="${filterKeyEsc}"
                data-submitter-label="${nameEsc}"
                role="button"
                tabindex="0"
                aria-pressed="${isActiveSub ? 'true' : 'false'}"
                title="Tap or click to filter sightings submitted by ${nameEsc}">
                <div class="user-submission-main">
                    <span class="rank-badge ${rankClass}">#${rank}</span>
                    <div class="user-submission-info">
                        <div class="user-submission-name-row">
                            <span class="user-submission-name" title="${nameEsc}">${nameEsc}</span>
                            <span class="role-badge ${roleClass}">${escapeHtml(roleRaw)}</span>
                        </div>
                        ${tgSubtext}
                        <div class="top-vehicle-meta">
                            <span><i class="fa-solid fa-car-side"></i> ${platesLabel}</span>
                            <span><i class="fa-regular fa-calendar-days"></i> ${daysLabel}</span>
                            <span><i class="fa-solid fa-chart-pie"></i> ${sharePct.toFixed(1)}%</span>
                            <span><i class="fa-regular fa-clock"></i> Last: ${lastEsc}</span>
                        </div>
                    </div>
                    <div class="top-vehicle-count">
                        <span class="occurrence-number">${count}</span>
                        <span class="occurrence-label">${subLabel}</span>
                    </div>
                </div>
                <div class="occurrence-bar-track" aria-hidden="true">
                    <div class="occurrence-bar-fill" style="width: ${barPct}%;"></div>
                </div>
            </article>
        `;
    });

    dom.userSubmissionsList.innerHTML = html;

    // Clicking or tapping a submission card filters the sightings list to that user's submissions
    dom.userSubmissionsList.querySelectorAll('.user-submission-card').forEach(card => {
        const triggerSubFilter = () => {
            const key = card.dataset.submitterKey || '';
            const label = card.dataset.submitterLabel || key;
            filterBySubmitter(key, label);
        };
        card.addEventListener('click', () => triggerSubFilter());
        card.addEventListener('keydown', (e) => {
            if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                triggerSubFilter();
            }
        });
    });

    updateUserSubmissionActiveHighlight();

    if (dom.userSubmissionsLegacyNote) {
        if (unattributedSubs > 0) {
            dom.userSubmissionsLegacyNote.innerHTML = `<i class="fa-solid fa-circle-info"></i> Plus <strong>${unattributedSubs}</strong> earlier sighting${unattributedSubs === 1 ? '' : 's'} recorded before per-user tracking was enabled (${attributedSubs} attributed of ${totalSubs} total).`;
            dom.userSubmissionsLegacyNote.classList.remove('hidden');
        } else {
            dom.userSubmissionsLegacyNote.classList.add('hidden');
        }
    }
}

function filterBySubmitter(submitterKey, submitterLabel) {
    const cleanKey = (submitterKey || '').trim();
    if (!cleanKey) return;

    const isClearing = Boolean(
        state.submitterFilter &&
        state.submitterFilter.key &&
        state.submitterFilter.key.toLowerCase() === cleanKey.toLowerCase()
    );

    if (isClearing) {
        state.submitterFilter = null;
    } else {
        // Clear any conflicting plate filter so clicking a user card shows all of their submissions
        dom.searchPlate.value = '';
        state.searchQuery = '';
        state.submitterFilter = {
            key: cleanKey,
            label: submitterLabel || cleanKey,
            window: state.userSubmissionsWindow || '30d'
        };
    }

    updateTopVehicleActiveHighlight();
    updateUserSubmissionActiveHighlight();
    fetchDetections();

    if (!isClearing && dom.detectionsSection) {
        dom.detectionsSection.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
}

function updateUserSubmissionActiveHighlight() {
    if (!dom.userSubmissionsList) return;
    const activeKey = state.submitterFilter && state.submitterFilter.key
        ? state.submitterFilter.key.toLowerCase()
        : '';
    dom.userSubmissionsList.querySelectorAll('.user-submission-card').forEach(card => {
        const cardKey = (card.dataset.submitterKey || '').toLowerCase();
        const isMatch = Boolean(activeKey && cardKey === activeKey);
        card.classList.toggle('active-filter', isMatch);
        card.setAttribute('aria-pressed', isMatch ? 'true' : 'false');
    });
}

function filterByTopVehiclePlate(plate) {
    const cleanPlate = (plate || '').trim();
    if (!cleanPlate) return;

    const currentNorm = (state.searchQuery || '').replace(/\s+/g, '').toUpperCase();
    const targetNorm = cleanPlate.replace(/\s+/g, '').toUpperCase();
    const isClearing = currentNorm === targetNorm;

    if (isClearing) {
        // Clicking the already-active plate clears the filter
        dom.searchPlate.value = '';
        state.searchQuery = '';
    } else {
        state.submitterFilter = null;
        dom.searchPlate.value = cleanPlate;
        state.searchQuery = cleanPlate;
    }

    updateTopVehicleActiveHighlight();
    updateUserSubmissionActiveHighlight();
    fetchDetections();

    if (!isClearing && dom.detectionsSection) {
        dom.detectionsSection.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
}

function updateTopVehicleActiveHighlight() {
    const currentQuery = (state.searchQuery || '').trim();
    const currentNorm = currentQuery.replace(/\s+/g, '').toUpperCase();
    let matchedPlate = '';

    if (dom.topVehiclesList) {
        dom.topVehiclesList.querySelectorAll('.top-vehicle-card').forEach(card => {
            const cardPlate = card.dataset.plate || '';
            const isMatch = Boolean(currentNorm && cardPlate.replace(/\s+/g, '').toUpperCase() === currentNorm);
            card.classList.toggle('active-filter', isMatch);
            card.setAttribute('aria-pressed', isMatch ? 'true' : 'false');
            if (isMatch) matchedPlate = cardPlate;
        });
    }

    if (dom.topVehiclesFilterHint && dom.activeFilterPlate) {
        const activeSub = state.submitterFilter && state.submitterFilter.key ? state.submitterFilter : null;
        const count = state.detections.length;
        const countLabel = `· ${count} ${count === 1 ? 'sighting' : 'sightings'}`;

        if (activeSub) {
            const winLabel = TOP_WINDOW_LABELS[activeSub.window] || 'Selected period';
            if (dom.activeFilterPrefix) dom.activeFilterPrefix.textContent = 'Sightings submitted by';
            dom.activeFilterPlate.textContent = activeSub.label || activeSub.key;
            if (dom.activeFilterExtra) {
                dom.activeFilterExtra.textContent = currentQuery
                    ? `(${winLabel}) matching ${currentQuery.toUpperCase()}`
                    : `(${winLabel})`;
            }
            if (dom.activeFilterCount) dom.activeFilterCount.textContent = countLabel;
            dom.topVehiclesFilterHint.classList.remove('hidden');
        } else if (currentQuery) {
            if (dom.activeFilterPrefix) dom.activeFilterPrefix.textContent = 'Sightings list filtered by plate';
            dom.activeFilterPlate.textContent = matchedPlate || currentQuery.toUpperCase();
            if (dom.activeFilterExtra) dom.activeFilterExtra.textContent = '';
            if (dom.activeFilterCount) dom.activeFilterCount.textContent = countLabel;
            dom.topVehiclesFilterHint.classList.remove('hidden');
        } else {
            dom.topVehiclesFilterHint.classList.add('hidden');
        }
    }
}

function openVehicleSnapshotModal(fileId, plate, vehicleSpecs, lastSeen) {
    if (!fileId) return;
    resetImageZoom();

    dom.modalPlate.innerText = plate || 'UNKNOWN';
    dom.modalConfidence.innerText = 'Latest Snapshot';
    dom.modalConfidence.className = '';
    dom.modalVehicle.innerText = vehicleSpecs || '---';
    dom.modalTimestamp.innerText = lastSeen || '---';

    dom.imageModal.classList.add('active');
    dom.modalLoading.style.display = 'block';
    dom.modalImage.style.opacity = '0';
    dom.modalImage.src = `/api/media/full/${encodeURIComponent(fileId)}`;

    dom.modalImage.onload = () => {
        dom.modalLoading.style.display = 'none';
        dom.modalImage.style.opacity = '1';
        dom.modalImage.style.transition = 'opacity 0.3s ease';
    };

    dom.modalImage.onerror = () => {
        dom.modalLoading.style.display = 'none';
        dom.modalImage.alt = 'Failed to load high-resolution image.';
    };
}

// --- DATA FETCHING & RENDER ---

async function fetchDetections() {
    if (!state.user) return;
    
    // Construct query parameters
    const params = new URLSearchParams();
    if (state.searchQuery) {
        params.append('plate', state.searchQuery);
    }
    if (state.submitterFilter && state.submitterFilter.key) {
        params.append('submitted_by', state.submitterFilter.key);
        if (state.submitterFilter.window) {
            params.append('window', state.submitterFilter.window);
        }
    }
    
    // Select specific columns to reduce data transfer
    if (state.visibleColumns.length > 0) {
        params.append('columns', state.visibleColumns.join(','));
    }
    
    try {
        dom.tableBody.innerHTML = `<tr><td colspan="${state.visibleColumns.length + 2}" class="text-center">Loading sightings database...</td></tr>`;
        if (dom.mobileCardsContainer) {
            dom.mobileCardsContainer.innerHTML = `<div class="mobile-card-empty">Loading sightings database...</div>`;
        }
        
        const response = await fetch(`/api/detections?${params.toString()}`);
        if (!response.ok) {
            if (response.status === 401) {
                transitionToLogin();
                return;
            }
            throw new Error('Server returned error status');
        }
        
        const data = await response.json();
        // Hydrate tagsByPlate from enriched detections if present
        data.forEach(item => {
            if (item.plate_number && item.tag_category) {
                const key = normalizePlateKey(item.plate_number);
                if (key && !state.tagsByPlate[key]) {
                    state.tagsByPlate[key] = {
                        plate_number: item.plate_number,
                        category: item.tag_category,
                        notes: item.tag_notes || '',
                        alert_on_sighting: item.alert_on_sighting || 0
                    };
                }
            }
        });
        state.originalDetections = data;
        sortDetections();
        renderTableBody();
        updateTopVehicleActiveHighlight();
    } catch (e) {
        console.error('Failed to load database logs:', e);
        dom.tableBody.innerHTML = `<tr><td colspan="${state.visibleColumns.length + 2}" class="text-center" style="color: var(--color-danger);"><i class="fa-solid fa-circle-xmark"></i> Failed to query database logs.</td></tr>`;
        if (dom.mobileCardsContainer) {
            dom.mobileCardsContainer.innerHTML = `<div class="mobile-card-empty" style="color: var(--color-danger);"><i class="fa-solid fa-circle-xmark"></i> Failed to query database logs.</div>`;
        }
    }
}

function renderTableBody() {
    if (state.detections.length === 0) {
        dom.tableBody.innerHTML = `<tr><td colspan="${state.visibleColumns.length + 2}" class="text-center">No sightings found matching filters.</td></tr>`;
        if (dom.mobileCardsContainer) {
            dom.mobileCardsContainer.innerHTML = `<div class="mobile-card-empty">No sightings found matching filters.</div>`;
        }
        return;
    }
    
    // Reset select-all checkbox when reloading content
    const selectAll = document.getElementById('select-all-checkbox');
    if (selectAll) selectAll.checked = false;
    
    let html = '';
    let cardsHtml = '';
    state.detections.forEach(item => {
        html += `<tr class="table-row-hover">`;
        
        // 0. Row Selection Checkbox
        html += `
            <td>
                <input type="checkbox" class="row-checkbox" value="${item.id}" onchange="syncRowCheckbox(${item.id}, this.checked)" onclick="event.stopPropagation()">
            </td>
        `;
        
        // 1. Thumbnail rendering
        if (item.file_id) {
            html += `
                <td>
                    <div class="vehicle-thumbnail" onclick="openModal('${item.file_id}', ${item.id})">
                        <img src="/api/media/thumbnail/${item.file_id}" alt="Vehicle" loading="lazy">
                    </div>
                </td>
            `;
        } else {
            html += `
                <td>
                    <div class="vehicle-thumbnail no-image">
                        <i class="fa-solid fa-car" style="color: var(--color-text-dim); font-size: 1.2rem; display: flex; align-items: center; justify-content: center; height: 100%;"></i>
                    </div>
                </td>
            `;
        }
        
        // 2. Visible Columns rendering
        state.visibleColumns.forEach(col => {
            let val = item[col];
            if (val === undefined || val === null || val === '') {
                val = '<span style="color: var(--color-text-dim);">---</span>';
            }
            
            // Format column values for aesthetics
            if (col === 'plate_number' && item[col]) {
                const plateRaw = item[col];
                const plateEsc = escapeHtml(plateRaw);
                const cachedTag = getVehicleTagForPlate(plateRaw);
                const effCat = item.tag_category || (cachedTag ? cachedTag.category : null);
                const effNotes = item.tag_notes || (cachedTag ? cachedTag.notes : '') || '';
                const effAlert = item.alert_on_sighting ?? (cachedTag ? cachedTag.alert_on_sighting : 0);
                const tagPill = effCat ? renderTagPillHtml(effCat, effNotes, effAlert) : '';
                const rowSpecs = [
                    capitalizeWord(item.vehicle_color),
                    capitalizeWord(item.vehicle_make),
                    capitalizeWord(item.vehicle_model)
                ].filter(Boolean).join(' ');
                const tagActionBtn = canManageTags()
                    ? `<button type="button" class="table-tag-btn ${effCat ? 'has-tag' : ''}" data-plate="${plateEsc}" data-specs="${escapeHtml(rowSpecs)}" title="${effCat ? 'Edit or remove tag' : 'Tag or watchlist vehicle'}" aria-label="${effCat ? 'Edit tag' : 'Tag'} ${plateEsc}"><i class="fa-solid fa-tag"></i> <span>${effCat ? 'Edit' : 'Tag'}</span></button>`
                    : '';
                html += `<td><div class="plate-cell-group"><span class="plate-badge">${plateEsc}</span>${tagPill}${tagActionBtn}</div></td>`;
            } else if (col === 'confidence' && item[col] !== null) {
                const conf = parseFloat(item[col]);
                let confClass = 'conf-low';
                if (conf >= 90) confClass = 'conf-high';
                else if (conf >= 75) confClass = 'conf-med';
                html += `<td><span class="${confClass}">${conf.toFixed(1)}%</span></td>`;
            } else if (col === 'vehicle_make' || col === 'vehicle_model' || col === 'vehicle_color') {
                // Capitalize first letters for cleaner display
                const capVal = typeof val === 'string' ? val.charAt(0).toUpperCase() + val.slice(1) : val;
                html += `<td>${capVal}</td>`;
            } else {
                html += `<td>${val}</td>`;
            }
        });
        
        html += `</tr>`;

        // 3. Synchronized Mobile Card rendering (<= 768px)
        const plateText = item.plate_number || 'UNKNOWN';
        const plateEsc = escapeHtml(plateText);
        const cachedTag = getVehicleTagForPlate(plateText);
        const effCat = item.tag_category || (cachedTag ? cachedTag.category : null);
        const effNotes = item.tag_notes || (cachedTag ? cachedTag.notes : '') || '';
        const effAlert = item.alert_on_sighting ?? (cachedTag ? cachedTag.alert_on_sighting : 0);
        const mobileTagPill = effCat ? renderTagPillHtml(effCat, effNotes, effAlert) : '';
        const confVal = (item.confidence !== null && item.confidence !== undefined) ? parseFloat(item.confidence) : null;
        let confBadgeHtml = '';
        if (confVal !== null && !Number.isNaN(confVal)) {
            const confClass = confVal >= 90 ? 'conf-high' : (confVal >= 75 ? 'conf-med' : 'conf-low');
            confBadgeHtml = `<span class="${confClass}">${confVal.toFixed(1)}%</span>`;
        }

        const specParts = [];
        ['vehicle_color', 'vehicle_make', 'vehicle_model', 'year', 'body_type'].forEach(field => {
            if (item[field]) {
                const s = String(item[field]);
                specParts.push(s.charAt(0).toUpperCase() + s.slice(1));
            }
        });
        const specsText = specParts.length > 0 ? specParts.join(' · ') : 'Vehicle details unavailable';
        const specsEsc = escapeHtml(specsText);

        const thumbHtml = item.file_id
            ? `<div class="vehicle-thumbnail sighting-card-thumb" onclick="openModal('${item.file_id}', ${item.id})"><img src="/api/media/thumbnail/${item.file_id}" alt="Vehicle" loading="lazy"></div>`
            : `<div class="vehicle-thumbnail sighting-card-thumb no-image"><i class="fa-solid fa-car" style="color: var(--color-text-dim); font-size: 1.35rem; display: flex; align-items: center; justify-content: center; height: 100%;"></i></div>`;

        const cardOpenAttr = item.file_id ? `onclick="openModal('${item.file_id}', ${item.id})"` : '';
        const mobileTagBtnHtml = canManageTags() && item.plate_number
            ? `<button type="button" class="card-tag-btn sighting-card-tag-btn ${effCat ? 'has-tag' : ''}" data-plate="${plateEsc}" data-specs="${specsEsc}" aria-label="${effCat ? 'Edit tag' : 'Tag vehicle'} ${plateEsc}"><i class="fa-solid fa-tag"></i> <span>${effCat ? 'Edit Tag' : 'Tag'}</span></button>`
            : '';

        cardsHtml += `
            <article class="sighting-card">
                <div class="sighting-card-check">
                    <input type="checkbox" class="mobile-row-checkbox" value="${item.id}" aria-label="Select sighting ${plateEsc}" onchange="syncRowCheckbox(${item.id}, this.checked)" onclick="event.stopPropagation()">
                </div>
                ${thumbHtml}
                <div class="sighting-card-body" ${cardOpenAttr}>
                    <div class="sighting-card-top">
                        <div class="sighting-card-plate-wrap">
                            <span class="plate-badge">${plateEsc}</span>
                            ${mobileTagPill}
                        </div>
                        ${confBadgeHtml}
                    </div>
                    <div class="sighting-card-specs">${specsEsc}</div>
                    <div class="sighting-card-footer">
                        <div class="sighting-card-meta">
                            ${item.detection_date ? `<span><i class="fa-regular fa-calendar"></i>${item.detection_date}</span>` : ''}
                            ${item.detection_time ? `<span><i class="fa-regular fa-clock"></i>${item.detection_time}</span>` : ''}
                        </div>
                        ${mobileTagBtnHtml}
                    </div>
                </div>
            </article>
        `;
    });
    
    dom.tableBody.innerHTML = html;
    dom.tableBody.querySelectorAll('.table-tag-btn').forEach(btn => {
        btn.addEventListener('click', (e) => {
            e.stopPropagation();
            openTagModal(btn.dataset.plate || '', btn.dataset.specs || '');
        });
    });

    if (dom.mobileCardsContainer) {
        dom.mobileCardsContainer.innerHTML = cardsHtml;
        dom.mobileCardsContainer.querySelectorAll('.sighting-card-tag-btn').forEach(btn => {
            btn.addEventListener('click', (e) => {
                e.stopPropagation();
                openTagModal(btn.dataset.plate || '', btn.dataset.specs || '');
            });
        });
    }
}

// --- IMAGE MODAL CONTROLLERS ---

function openModal(fileId, recordId) {
    resetImageZoom();
    // Find record details in local cache
    const item = state.detections.find(d => d.id === recordId);
    if (!item) return;
    
    // Set text elements
    state.activeImageModalPlate = item.plate_number || '';
    dom.modalPlate.innerText = item.plate_number || 'UNKNOWN';
    updateImageModalTagUI(state.activeImageModalPlate);
    
    const confidence = item.confidence ? parseFloat(item.confidence) : null;
    dom.modalConfidence.innerText = confidence ? `${confidence.toFixed(1)}%` : '---';
    dom.modalConfidence.className = ''; // reset class
    if (confidence) {
        if (confidence >= 90) dom.modalConfidence.classList.add('conf-high');
        else if (confidence >= 75) dom.modalConfidence.classList.add('conf-med');
        else dom.modalConfidence.classList.add('conf-low');
    }
    
    // Format specs make/model/color/year
    const specs = [];
    if (item.vehicle_color) specs.push(item.vehicle_color.charAt(0).toUpperCase() + item.vehicle_color.slice(1));
    if (item.vehicle_make) specs.push(item.vehicle_make.charAt(0).toUpperCase() + item.vehicle_make.slice(1));
    if (item.vehicle_model) specs.push(item.vehicle_model.charAt(0).toUpperCase() + item.vehicle_model.slice(1));
    if (item.year) specs.push(item.year);
    dom.modalVehicle.innerText = specs.length > 0 ? specs.join(' ') : '---';
    
    // Format date & time
    const timeInfo = [];
    if (item.detection_date) timeInfo.push(item.detection_date);
    if (item.detection_time) timeInfo.push(item.detection_time);
    dom.modalTimestamp.innerText = timeInfo.length > 0 ? timeInfo.join(' at ') : '---';
    
    // Show modal
    dom.imageModal.classList.add('active');
    dom.modalLoading.style.display = 'block';
    dom.modalImage.style.opacity = '0';
    
    // Set source image path
    dom.modalImage.src = `/api/media/full/${fileId}`;
    
    dom.modalImage.onload = () => {
        dom.modalLoading.style.display = 'none';
        dom.modalImage.style.opacity = '1';
        dom.modalImage.style.transition = 'opacity 0.3s ease';
    };
    
    dom.modalImage.onerror = () => {
        dom.modalLoading.style.display = 'none';
        dom.modalImage.alt = 'Failed to load high-resolution image.';
    };
}

function closeModal() {
    dom.imageModal.classList.remove('active');
    dom.modalImage.src = '';
    state.activeImageModalPlate = '';
    resetImageZoom();
}

// --- IMAGE ZOOM HELPER FUNCTIONS ---

function toggleImageZoom(e) {
    if (dom.modalImage.classList.contains('zoomed')) {
        resetImageZoom();
    } else {
        dom.modalImage.classList.add('zoomed');
        // Set initial zoom origin on click coordinate
        const container = dom.modalImage.parentElement;
        if (container) {
            const rect = container.getBoundingClientRect();
            const x = ((e.clientX - rect.left) / rect.width) * 100;
            const y = ((e.clientY - rect.top) / rect.height) * 100;
            dom.modalImage.style.transformOrigin = `${x}% ${y}%`;
        }
    }
}

function resetImageZoom() {
    dom.modalImage.classList.remove('zoomed');
    dom.modalImage.style.transform = '';
    dom.modalImage.style.transformOrigin = '';
}
