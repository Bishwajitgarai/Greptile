marked.setOptions({
    highlight: function(code, lang) {
        const language = hljs.getLanguage(lang) ? lang : 'plaintext';
        return hljs.highlight(code, { language }).value;
    },
    langPrefix: 'hljs language-'
});

// Elements
const tabChat = document.getElementById('tab-chat');
const tabWorkspaces = document.getElementById('tab-workspaces');
const pageChat = document.getElementById('chat-page');
const pageWorkspaces = document.getElementById('workspaces-page');

const onboardForm = document.getElementById('ws-onboard-form');
const repoUrlInput = document.getElementById('repo-url');
const branchSelect = document.getElementById('repo-branch');
const onboardBtn = document.getElementById('onboard-btn');
const progressContainer = document.getElementById('progress-container');
const progressFill = document.getElementById('progress-fill');
const progressText = document.getElementById('progress-text');
const btnSpan = document.querySelector('#onboard-btn span');

const chatForm = document.getElementById('chat-form');
const chatInput = document.getElementById('chat-input');
const chatMessages = document.getElementById('chat-messages');
const chatBtnIcon = document.querySelector('.send-icon');
const chatLoader = document.getElementById('chat-loader');

const repoList = document.getElementById('repo-list');
const tableBody = document.getElementById('workspace-table-body');
let ingestedWorkspaces = [];

// Tab Logic
tabChat.addEventListener('click', () => {
    tabChat.classList.add('active');
    tabWorkspaces.classList.remove('active');
    pageChat.classList.remove('hidden');
    pageWorkspaces.classList.add('hidden');
});
tabWorkspaces.addEventListener('click', () => {
    tabWorkspaces.classList.add('active');
    tabChat.classList.remove('active');
    pageWorkspaces.classList.remove('hidden');
    pageChat.classList.add('hidden');
});

// Initial Fetch
document.addEventListener('DOMContentLoaded', async () => {
    try {
        const res = await fetch('/api/workspaces');
        const data = await res.json();
        ingestedWorkspaces = data.map(w => ({ url: w.repo_url, branch: w.branch }));
        renderWorkspaces();
        renderTable();
    } catch(e) { console.error('Error fetching initial workspaces:', e); }
});

function renderWorkspaces() {
    if (ingestedWorkspaces.length === 0) {
        repoList.innerHTML = '<p class="empty-repos">No workspaces activated.</p>';
        return;
    }
    repoList.innerHTML = '';
    ingestedWorkspaces.forEach((workspace) => {
        const label = document.createElement('label');
        label.className = 'repo-checkbox-label';
        
        const checkbox = document.createElement('input');
        checkbox.type = 'checkbox';
        checkbox.checked = true; // Default true
        checkbox.dataset.url = workspace.url;
        checkbox.dataset.branch = workspace.branch;
        
        const meta = document.createElement('div');
        meta.className = 'repo-meta';
        const urlSpan = document.createElement('span');
        urlSpan.className = 'url';
        urlSpan.textContent = workspace.url.split('/').slice(-2).join('/');
        const branchSpan = document.createElement('span');
        branchSpan.className = 'branch';
        branchSpan.textContent = workspace.branch;
        
        meta.appendChild(urlSpan);
        meta.appendChild(branchSpan);
        label.appendChild(checkbox);
        label.appendChild(meta);
        repoList.appendChild(label);
    });
}

function renderTable() {
    tableBody.innerHTML = '';
    if (ingestedWorkspaces.length === 0) {
        tableBody.innerHTML = '<tr><td colspan="3" style="text-align: center; color: #888;">No workspaces found.</td></tr>';
        return;
    }
    
    ingestedWorkspaces.forEach(workspace => {
        const tr = document.createElement('tr');
        const tdRepo = document.createElement('td');
        tdRepo.textContent = workspace.url;
        const tdBranch = document.createElement('td');
        tdBranch.textContent = workspace.branch;
        
        const tdStatus = document.createElement('td');
        const statWrapper = document.createElement('div');
        statWrapper.style.display = 'flex';
        statWrapper.style.alignItems = 'center';
        statWrapper.style.gap = '8px';
        const dot = document.createElement('div');
        dot.style.width = '8px'; dot.style.height = '8px'; dot.style.borderRadius = '50%';
        const statText = document.createElement('span');
        statText.textContent = workspace.status || 'UNKNOWN';
        
        if (workspace.status === 'COMPLETED') {
             dot.style.background = '#10b981';
        } else if (workspace.status === 'FAILED') {
             dot.style.background = '#ef4444';
             statText.textContent = 'FAILED';
        } else {
             dot.style.background = '#eab308';
             dot.style.boxShadow = '0 0 8px #eab308';
             statText.textContent = `${workspace.status} (${workspace.progress || 0}%)`;
        }
        statWrapper.appendChild(dot);
        statWrapper.appendChild(statText);
        tdStatus.appendChild(statWrapper);

        const tdAction = document.createElement('td');
        const dBtn = document.createElement('button');
        dBtn.className = 'delete-btn';
        dBtn.textContent = 'Delete';
        dBtn.onclick = async () => {
            if(!confirm(`Delete ${workspace.url} branch ${workspace.branch}?`)) return;
            dBtn.textContent = "Deleting...";
            try {
                await fetch('/api/workspaces', {
                    method: 'DELETE',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({repo_url: workspace.url, branch: workspace.branch})
                });
                ingestedWorkspaces = ingestedWorkspaces.filter(w => w.url !== workspace.url || w.branch !== workspace.branch);
                renderWorkspaces();
                renderTable();
            } catch(e) {
                alert("Failed to delete.");
                dBtn.textContent = "Delete";
            }
        };
        tdAction.appendChild(dBtn);
        tr.appendChild(tdRepo);
        tr.appendChild(tdBranch);
        tr.appendChild(tdStatus);
        tr.appendChild(tdAction);
        tableBody.appendChild(tr);
    });
}

// Branch Fetching Logic
let fetchTimeout;
repoUrlInput.addEventListener('input', () => {
    clearTimeout(fetchTimeout);
    branchSelect.innerHTML = '<option value="">Typing...</option>';
    branchSelect.disabled = true;
    onboardBtn.disabled = true;
    
    const url = repoUrlInput.value.trim();
    if (!url || !url.startsWith('http')) {
        branchSelect.innerHTML = '<option value="">Paste valid URL above to fetch remote branches...</option>';
        return;
    }
    
    fetchTimeout = setTimeout(async () => {
        branchSelect.innerHTML = '<option value="">Fetching remote branches... ⏳</option>';
        try {
            const res = await fetch(`/api/branches?repo_url=${encodeURIComponent(url)}`);
            if (!res.ok) throw new Error("Failed");
            const data = await res.json();
            
            if (data.branches.length === 0) {
                branchSelect.innerHTML = '<option value="">No branches found.</option>';
                return;
            }
            
            branchSelect.innerHTML = '';
            data.branches.forEach(b => {
                const opt = document.createElement('option');
                opt.value = b;
                opt.textContent = b;
                if (b === 'main' || b === 'master') opt.selected = true;
                branchSelect.appendChild(opt);
            });
            branchSelect.disabled = false;
            onboardBtn.disabled = false;
            
        } catch (e) {
            branchSelect.innerHTML = '<option value="">Error fetching branches. Check URL.</option>';
        }
    }, 800);
});

onboardForm.addEventListener('submit', (e) => {
    e.preventDefault();
    const url = repoUrlInput.value.trim();
    const branch = branchSelect.value;
    if (!url || !branch) return;

    btnSpan.textContent = "Connecting...";
    progressContainer.classList.remove('hidden');
    progressFill.style.width = '0%';
    progressText.textContent = 'Initializing synchronization protocol...';
    
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${protocol}//${window.location.host}/ws/onboard`;
    const ws = new WebSocket(wsUrl);
    
    ws.onopen = () => {
        ws.send(JSON.stringify({ repo_url: url, branch: branch }));
    };
    
    ws.onmessage = (event) => {
        const data = JSON.parse(event.data);
        if (data.type === 'progress') {
            progressText.textContent = data.message;
            if (data.progress !== undefined) {
                progressFill.style.width = data.progress + '%';
            }
        } else if (data.type === 'success') {
            progressText.textContent = data.message;
            progressFill.style.width = '100%';
            progressFill.style.background = 'linear-gradient(90deg, #10b981, #00f0ff)';
            
            const isDuplicate = ingestedWorkspaces.find(w => w.url === url && w.branch === branch);
            if (!isDuplicate) {
                ingestedWorkspaces.push({url: url, branch: branch});
                renderWorkspaces();
                renderTable();
            }
            repoUrlInput.value = '';
            branchSelect.innerHTML = '<option value="">Paste valid URL above to fetch remote branches...</option>';
            branchSelect.disabled = true;
            onboardBtn.disabled = true;
            ws.close();
            
            // Auto switch back to chat page for easy testing
            setTimeout(() => {
                tabChat.click();
            }, 1000);
            
        } else if (data.type === 'error') {
            progressText.textContent = `Error: ${data.message}`;
            progressFill.style.background = '#ef4444';
            ws.close();
        }
    };
    
    ws.onclose = () => {
        btnSpan.textContent = "Initiate Sync";
        setTimeout(() => {
            if (progressFill.style.background !== '#ef4444') {
                progressContainer.classList.add('hidden');
                progressFill.style.background = 'linear-gradient(90deg, var(--neon-purple), var(--neon-cyan))';
            }
        }, 5000);
    };
});

function appendMessage(role, content) {
    const msgDiv = document.createElement('div');
    msgDiv.className = `message ${role}`;
    
    const avatar = document.createElement('div');
    avatar.className = `avatar ${role === 'system' ? 'neon' : 'user'}-avatar`;
    avatar.textContent = role === 'system' ? 'G' : 'U';
    
    const contentDiv = document.createElement('div');
    contentDiv.className = 'message-content';
    
    if (role === 'system') {
        contentDiv.innerHTML = marked.parse(content);
    } else {
        const p = document.createElement('p');
        p.textContent = content;
        contentDiv.appendChild(p);
    }
    
    msgDiv.appendChild(avatar);
    msgDiv.appendChild(contentDiv);
    
    chatMessages.appendChild(msgDiv);
    chatMessages.scrollTop = chatMessages.scrollHeight;
}

chatForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    const message = chatInput.value.trim();
    if (!message) return;

    const checkboxes = document.querySelectorAll('.repo-checkbox-label input[type="checkbox"]');
    const selectedRepos = [];
    checkboxes.forEach(cb => {
        if (cb.checked) {
            selectedRepos.push({ repo_url: cb.dataset.url, branch: cb.dataset.branch });
        }
    });

    if (selectedRepos.length === 0) {
        alert("Please select at least one workspace repository to query!");
        return;
    }

    appendMessage('user', message);
    chatInput.value = '';
    
    chatBtnIcon.classList.add('hidden');
    chatLoader.classList.remove('hidden');
    
    try {
        const response = await fetch('/api/chat', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ query: message, selected_repos: selectedRepos })
        });
        
        const data = await response.json();
        
        if (response.ok) {
            appendMessage('system', data.answer);
        } else {
            appendMessage('system', `**Error:** ${data.detail || 'Failed to get a response.'}`);
        }
    } catch (err) {
        appendMessage('system', '**Error:** Could not connect to the chat server.');
    } finally {
        chatBtnIcon.classList.remove('hidden');
        chatLoader.classList.add('hidden');
    }
});
