/* 登录页交互 —— 与表单结构解耦的纯 DOM 操作，无框架依赖。
 * 关键约定：
 *   1. 错误提示用 class 折叠（#loginError.is-on），不在 JS 里算高度；
 *   2. 提交按钮的加载态用 class（.is-busy），文字与转圈由 CSS 切换；
 *   3. 显示密码只切 input.type，不改 DOM 结构，焦点与光标位置不丢。
 */
(function () {
'use strict';

var loginForm = document.getElementById('loginForm');
var loginBtn = document.getElementById('loginBtn');
var rememberMe = document.getElementById('rememberMe');
var forgotPassword = document.getElementById('forgotPassword');
var authSwitch = document.getElementById('authSwitch');
var confirmPassword = document.getElementById('confirmPassword');
var registering = false;
var busy = false;
// ponytail: 复用同一表单和现有认证接口，不增加页面或依赖。
function setMode(register) {
    if (busy) return;
    registering = register;
    document.getElementById('loginTitle').textContent = register ? '创建屿链账号' : '欢迎来到屿链';
    document.getElementById('authSubtitle').textContent = register ? '注册后即可进入你的创作工作台' : '连接灵感，开启你的创作之旅';
    document.getElementById('confirmPasswordField').hidden = !register;
    document.getElementById('authSwitchHint').textContent = register ? '已有账号？' : '还没有账号？';
    authSwitch.textContent = register ? '返回登录' : '立即注册';
    loginBtn.querySelector('.label').textContent = register ? '注册并进入 →' : '登录 →';
    forgotPassword.hidden = register;
    passwordInput.autocomplete = register ? 'new-password' : 'current-password';
    confirmPassword.value = '';
    hideError();
    usernameInput.focus();
}
authSwitch.addEventListener('click', function () { setMode(!registering); });

/* 前端仅记住账号；不保存密码，也不改变现有令牌的存储契约。 */
try {
    var savedUsername = window.localStorage.getItem('xy_login_username');
    if (savedUsername) document.getElementById('username').value = savedUsername;
} catch (e) { /* 存储被浏览器禁用时仍允许登录。 */ }
rememberMe.addEventListener('change', function () {
    if (!rememberMe.checked) {
        try { window.localStorage.removeItem('xy_login_username'); } catch (e) { /* 不阻断输入。 */ }
    }
});
var loginError = document.getElementById('loginError');
var usernameInput = document.getElementById('username');
var passwordInput = document.getElementById('password');
var togglePwd = document.getElementById('togglePwd');

/* 背景引擎：预设由 login-bg.js 注册表提供（?bg= 或 localStorage 可切换） */
if (window.LoginBg) window.LoginBg.mount(document.getElementById('bgCanvas'));

var errorText = loginError.firstElementChild;

function showError(msg, field, ok) {
    errorText.textContent = msg;
    loginError.classList.toggle('is-ok', !!ok);
    loginError.classList.add('is-on');
    if (field) field.focus();
}
function hideError() {
    loginError.classList.remove('is-ok');
    if (!loginError.classList.contains('is-on')) return;
    loginError.classList.remove('is-on');
    // 等折叠过渡结束再清文字，避免残影
    window.setTimeout(function () {
        if (!loginError.classList.contains('is-on')) errorText.textContent = '';
    }, 240);
}
function setBusy(value) {
    busy = value;
    loginBtn.classList.toggle('is-busy', busy);
    loginBtn.disabled = busy;
    forgotPassword.disabled = busy;
    authSwitch.disabled = busy;
    [usernameInput, passwordInput, confirmPassword].forEach(function (input) { input.disabled = busy; });
    loginBtn.setAttribute('aria-busy', busy ? 'true' : 'false');
}
function enterApp(data) {
    try {
        if (rememberMe.checked) window.localStorage.setItem('xy_login_username', usernameInput.value.trim());
        else window.localStorage.removeItem('xy_login_username');
    } catch (e) { /* 记住账号失败不阻断登录。 */ }
    window.localStorage.setItem('xy_auth_token', data.token);
    window.localStorage.setItem('xy_auth_user', JSON.stringify({ username: data.username, is_admin: data.is_admin }));
    window.location.href = '/static/index.html';
}

async function submitAuth(path, label) {
    if (busy) return;
    var username = usernameInput.value.trim();
    var password = passwordInput.value;
    if (!username) { showError('请输入用户名', usernameInput); return; }
    if (!password) { showError('请输入密码', passwordInput); return; }
    if (registering && password !== confirmPassword.value) { showError('两次输入的密码不一致', confirmPassword); return; }
    hideError();
    setBusy(true);
    try {
        var resp = await fetch(path, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ username: username, password: password })
        });
        if (!resp.ok) {
            var err = await resp.json().catch(function () { return {}; });
            showError(typeof err.detail === 'string' ? err.detail : (label + '失败，请检查用户名和密码'));
            return;
        }
        enterApp(await resp.json());
    } catch (e) {
        showError('网络错误，请稍后重试');
    } finally {
        setBusy(false);
    }
}

function doLogin() { return submitAuth(registering ? '/api/auth/register' : '/api/auth/login', registering ? '注册' : '登录'); }

/* 忘记密码：本机直连自助重置（不再要恢复码；局域网访客与跨站请求后端会拒） */
var recoverDialog = document.getElementById('recoverDialog');
var recoverForm = document.getElementById('recoverForm');
var recoverUser = document.getElementById('recoverUser');
var recoverPassword = document.getElementById('recoverPassword');
var recoverConfirm = document.getElementById('recoverConfirm');
var recoverSubmit = document.getElementById('recoverSubmit');
var recoverCancel = document.getElementById('recoverCancel');
var recoverError = document.getElementById('recoverError');
var recoverErrorText = recoverError.firstElementChild;
var recoverLocal = true;   // 先乐观；info 接口回来再校正

function showRecoverError(msg) {
    recoverErrorText.textContent = msg;
    recoverError.classList.add('is-on');
}
function clearRecoverError() {
    recoverError.classList.remove('is-on');
    recoverErrorText.textContent = '';
}
[recoverUser, recoverPassword, recoverConfirm].forEach(function (el) {
    el.addEventListener('input', clearRecoverError);
});
recoverCancel.addEventListener('click', function () { recoverDialog.close(); });
recoverDialog.addEventListener('close', function () { recoverSubmit.disabled = false; });

recoverForm.addEventListener('submit', function (e) {
    e.preventDefault();
    var user = recoverUser.value.trim();
    var pwd = recoverPassword.value;
    if (!user) { showRecoverError('请填要重置的用户名'); recoverUser.focus(); return; }
    if (!pwd) { showRecoverError('请填新密码'); recoverPassword.focus(); return; }
    if (pwd !== recoverConfirm.value) { showRecoverError('两次输入的新密码不一致'); recoverConfirm.focus(); return; }
    clearRecoverError();
    recoverSubmit.disabled = true;
    fetch('/api/auth/recover', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: user, new_password: pwd })
    }).then(function (resp) {
        return resp.json().catch(function () { return {}; }).then(function (data) {
            if (!resp.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '重置失败');
            return data;
        });
    }).then(function (data) {
        recoverDialog.close();
        usernameInput.value = data.username;
        passwordInput.value = '';
        passwordInput.focus();
        showError((data.created ? '已重建账号 ' + data.username + '，' : '密码已重设，') + '请用新密码登录', null, true);
        try { window.localStorage.setItem('xy_login_username', data.username); } catch (err) { /* 记住账号失败不阻断 */ }
    }).catch(function (err) {
        showRecoverError(err.message);
    }).then(function () {
        recoverSubmit.disabled = !recoverLocal;
    });
});

function openRecoverDialog() {
    if (busy) return;
    recoverUser.value = usernameInput.value.trim();
    recoverPassword.value = '';
    recoverConfirm.value = '';
    clearRecoverError();
    recoverSubmit.disabled = false;
    recoverLocal = true;
    fetch('/api/auth/recover/info').then(function (r) {
        if (!r.ok) throw new Error('stale');
        return r.json();
    }).then(function (info) {
        recoverLocal = !!info.local;
        if (!info.local) {
            recoverSubmit.disabled = true;
            showRecoverError('当前不是主机本机访问，不能在这里重置密码。');
        }
    }).catch(function () {
        /* 接口还没起来（服务是旧版），别把 404 当成「非本机」 */
        recoverLocal = false;
        recoverSubmit.disabled = true;
        showRecoverError('服务还没更新到这一版，请重启 Islechain 后再试。');
    });
    if (typeof recoverDialog.showModal === 'function') recoverDialog.showModal();
    else recoverDialog.setAttribute('open', '');
    window.setTimeout(function () { recoverUser.focus(); }, 0);
}


loginForm.addEventListener('submit', function (e) {
    e.preventDefault();
    doLogin();
});
forgotPassword.addEventListener('click', openRecoverDialog);

/* 开始修正输入时立刻收起错误，不打断输入 */
[usernameInput, passwordInput, confirmPassword].forEach(function (el) {
    el.addEventListener('input', hideError);
});

/* 显示/隐藏密码：只切 type，焦点与光标位置保持不变 */
togglePwd.addEventListener('click', function () {
    var show = passwordInput.type === 'password';
    passwordInput.type = show ? 'text' : 'password';
    togglePwd.setAttribute('aria-pressed', show ? 'true' : 'false');
    togglePwd.setAttribute('aria-label', show ? '隐藏密码' : '显示密码');
    passwordInput.focus();
});

usernameInput.addEventListener('keydown', function (e) {
    if (e.key === 'Enter') { e.preventDefault(); doLogin(); }
});
confirmPassword.addEventListener('keydown', function (e) {
    if (e.key === 'Enter') { e.preventDefault(); doLogin(); }
});
passwordInput.addEventListener('keydown', function (e) {
    if (e.key === 'Enter') { e.preventDefault(); doLogin(); }
});

/* 光之解锁：聚焦输入框时让背景极光收束包裹它；离开表单才散开 */
function focusFieldAt(el) {
    if (!window.LoginBg || !el) return;
    var r = el.getBoundingClientRect();
    if (!r.width || !r.height) return;
    var nx = (r.left + r.width / 2) / window.innerWidth;
    var ny = (r.top + r.height / 2) / window.innerHeight;
    window.LoginBg.setFocus(nx, ny, true);
}
function maybeUnfocus() {
    if (!window.LoginBg) return;
    window.setTimeout(function () {
        var a = document.activeElement;
        if (a !== usernameInput && a !== passwordInput) {
            window.LoginBg.setFocus(null, null, false);
        }
    }, 0);
}
usernameInput.addEventListener('focus', function () { focusFieldAt(usernameInput); });
passwordInput.addEventListener('focus', function () { focusFieldAt(passwordInput); });
usernameInput.addEventListener('blur', maybeUnfocus);
passwordInput.addEventListener('blur', maybeUnfocus);
})();
