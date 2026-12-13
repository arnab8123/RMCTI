const Notifications = { refresh: async () => {} };

const Auth = {
  async role(role) {
    try {
      return this.bindRole(role, await Api.get('/auth/me'));
    } catch (error) {
      if (error.status === 401 || error.status === 403) {
        location.href = '../login.html';
        return null;
      }
      throw error;
    }
  },

  bindRole(role, user) {
    if (!user || user.role !== role) {
      location.href = '../login.html';
      return null;
    }
    sessionStorage.setItem('user', JSON.stringify(user));
    document.querySelectorAll('[data-user]').forEach((el) => { el.textContent = user.name || user.username || ''; });
    document.querySelectorAll('[data-admin-name]').forEach((el) => { el.textContent = user.name || user.username || 'Admin'; });

    const logout = document.querySelector('[data-logout]');
    if (logout && !logout.dataset.rmctiLogoutBound) {
      logout.dataset.rmctiLogoutBound = '1';
      logout.type = 'button';
      logout.addEventListener('click', async (event) => {
        event.preventDefault();
        event.stopPropagation();
        logout.disabled = true;
        try {
          await Api.post('/auth/logout', {});
          sessionStorage.clear();
          localStorage.removeItem('rmcti_user');
          location.href = '../login.html';
        } catch (error) {
          if (error.status !== 401) U.toast('Could not sign out. Please try again.', 'error');
        } finally {
          logout.disabled = false;
        }
      });
    }
    return user;
  }
};
