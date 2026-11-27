import secrets

import streamlit as st

from .db import create_user, get_user_by_email, init_db, list_users, verify_password


# Altere para True para reativar login e permissões.
AUTH_ENABLED = False


ROLE_PERMISSIONS = {
    "admin": {
        "overview",
        "vendas",
        "devolucoes",
        "transferencias",
        "bonificacoes",
        "canceladas",
        "cfops",
        "regioes",
        "fretes",
        "relatorios",
        "usuarios",
    },

    "gestor": {
        "overview",
        "vendas",
        "devolucoes",
        "transferencias",
        "bonificacoes",
        "canceladas",
        "cfops",
        "regioes",
        "fretes",
        "relatorios",
    },

    "fiscal": {
        "overview",
        "devolucoes",
        "transferencias",
        "bonificacoes",
        "canceladas",
        "cfops",
        "fretes",
        "relatorios",
    },

    "comercial": {
        "overview",
        "vendas",
        "regioes",
        "fretes",
        "relatorios",
    },
}


ROLE_LABELS = {
    "admin": "Administrador",
    "gestor": "Gestor",
    "fiscal": "Fiscal",
    "comercial": "Comercial",
}


def current_user():
    return st.session_state.get("user")


def has_permission(page_key):
    user = current_user()
    if not user:
        return False
    return page_key in ROLE_PERMISSIONS.get(user.get("role"), set())


def login(email, password):
    user = get_user_by_email(email.strip())
    if not user or not verify_password(password, user["password_hash"]):
        return False
    st.session_state["user"] = {
        "id": user["id"],
        "name": user["name"],
        "email": user["email"],
        "role": user["role"],
    }
    return True


def logout():
    st.session_state.pop("user", None)


def render_login():
    st.title("Dashboard de Faturamento NF-e")
    st.caption("Entre para acessar as análises.")

    with st.form("login_form"):
        email = st.text_input("E-mail")
        password = st.text_input("Senha", type="password")
        submitted = st.form_submit_button("Entrar", width="stretch")

    if submitted:
        if login(email, password):
            st.rerun()
        st.error("E-mail ou senha inválidos.")


def require_login(page_key=None):
    # Com AUTH_ENABLED=False, todas as páginas ficam acessíveis sem login.
    # Para reativar a autenticação, altere AUTH_ENABLED para True.
    if not AUTH_ENABLED:
        return

    init_db()
    if current_user() is None:
        render_login()
        st.stop()

    if page_key and not has_permission(page_key):
        st.error("Você não tem permissão para acessar esta página.")
        st.stop()

def render_user_sidebar():
    user = current_user()
    if not user:
        return

    with st.sidebar:
        st.markdown("---")
        st.caption("Usuário")
        st.write(f"**{user['name']}**")
        st.caption(f"{user['email']} · {ROLE_LABELS.get(user['role'], user['role'])}")
        if st.button("Sair", width="stretch"):
            logout()
            st.rerun()

def render_admin_sidebar():
    if not has_permission("usuarios"):
        return

    st.subheader("Usuários")

    st.dataframe(
        list_users(),
        width="stretch",
        hide_index=True,
        height=180,
    )

    with st.expander("Novo usuário"):

        with st.form("create_user_form"):

            name = st.text_input("Nome")
            email = st.text_input("E-mail")

            role = st.selectbox(
                "Perfil",
                options=list(ROLE_LABELS.keys()),
                format_func=lambda x: ROLE_LABELS[x],
                index=1,
            )

            password = st.text_input(
                "Senha",
                type="password"
            )

            gerar = st.checkbox(
                "Gerar senha automaticamente",
                value=True
            )

            enviar = st.form_submit_button("Criar")

            if enviar:

                if gerar and not password:
                    password = secrets.token_urlsafe(10)

                create_user(name, email, password, role)

                st.success(f"Senha: {password}")

def render_user_admin():
    if not has_permission("usuarios"):
        return

    st.subheader("Usuários")
    with st.expander("Criar novo usuário"):
        with st.form("create_user_form"):
            name = st.text_input("Nome")
            email = st.text_input("E-mail")
            role = st.selectbox(
                "Perfil",
                options=list(ROLE_LABELS.keys()),
                format_func=lambda value: ROLE_LABELS[value],
                index=1,
            )
            password = st.text_input("Senha temporária", type="password")
            gerar_senha = st.checkbox("Gerar senha temporária automaticamente", value=True)
            submitted = st.form_submit_button("Criar usuário")

        if submitted:
            if gerar_senha and not password:
                password = secrets.token_urlsafe(10)
            if not name or not email or not password:
                st.error("Preencha nome, e-mail e senha.")
            else:
                try:
                    create_user(name, email, password, role)
                    st.success(f"Usuário criado. Senha temporária: {password}")
                except Exception as exc:
                    st.error(f"Não foi possível criar o usuário: {exc}")

    st.dataframe(list_users(), width="stretch", hide_index=True)
