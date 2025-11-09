import { useState, useEffect } from 'react';
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import Login from './pages/Login';
import ManagerDashboard from './pages/ManagerDashboard';
import StoreOwnerDashboard from './pages/StoreOwnerDashboard';
import CustomerView from './pages/CustomerView';
import { Toaster } from './components/ui/sonner';
import './App.css';

function App() {
  const [user, setUser] = useState(null);

  // Load user from localStorage if available
  useEffect(() => {
    const storedUser = localStorage.getItem('user');
    const storedToken = localStorage.getItem('token');
    if (storedUser && storedToken) {
      setUser(JSON.parse(storedUser));
    }
  }, []);

  const handleLogin = (userData, token) => {
    setUser(userData);
    localStorage.setItem('user', JSON.stringify(userData));
    localStorage.setItem('token', token);
  };

  const handleLogout = () => {
    setUser(null);
    localStorage.removeItem('user');
    localStorage.removeItem('token');
    localStorage.removeItem('cart');
  };

  return (
    <div className="App">
      <BrowserRouter>
        <Routes>
          {/* LOGIN PAGE */}
          <Route
            path="/login"
            element={!user ? <Login onLogin={handleLogin} /> : <Navigate to="/" />}
          />

          {/* ROOT PATH → Redirect to role-based dashboard */}
          <Route
            path="/"
            element={
              user ? (
                user.role === 'manager' ? (
                  <Navigate to="/manager" />
                ) : user.role === 'store_owner' ? (
                  <Navigate to="/store_owner" />
                ) : (
                  <Navigate to="/customer" />
                )
              ) : (
                <Navigate to="/login" />
              )
            }
          />

          {/* ROLE-BASED DASHBOARDS */}
          <Route
            path="/manager"
            element={
              user?.role === 'manager' ? (
                <ManagerDashboard user={user} onLogout={handleLogout} />
              ) : (
                <Navigate to="/login" />
              )
            }
          />
          <Route
            path="/store_owner"
            element={
              user?.role === 'store_owner' ? (
                <StoreOwnerDashboard user={user} onLogout={handleLogout} />
              ) : (
                <Navigate to="/login" />
              )
            }
          />
          <Route
            path="/customer"
            element={
              user?.role === 'customer' ? (
                <CustomerView user={user} onLogout={handleLogout} />
              ) : (
                <Navigate to="/login" />
              )
            }
          />
        </Routes>
      </BrowserRouter>

      <Toaster position="top-right" />
    </div>
  );
}

export default App;
