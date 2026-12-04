"""Console de emergência do portal (só funciona NESTE computador, com esta conta do Windows).

Use para criar o primeiro administrador e quando o administrador não consegue
entrar (esqueceu a senha, perdeu o celular da verificação em 2 etapas).
A senha é digitada aqui e não aparece na tela; nada é apagado.

  venv\\Scripts\\python.exe admin_local.py criar-admin
  venv\\Scripts\\python.exe admin_local.py redefinir-senha <usuario>
  venv\\Scripts\\python.exe admin_local.py desligar-2fa <usuario>
  venv\\Scripts\\python.exe admin_local.py desbloquear <usuario>
  venv\\Scripts\\python.exe admin_local.py usuarios
  venv\\Scripts\\python.exe admin_local.py verificar-registro
"""
import getpass
import sys

from servidor import banco, contas, registro, senhas

QUEM = "console desta máquina"


def pedir_senha(login, nome):
    while True:
        senha = getpass.getpass("Senha (não aparece ao digitar): ")
        erros = senhas.problemas(senha, login, nome)
        if erros:
            print(" - " + "\n - ".join(erros))
            continue
        if getpass.getpass("Repita a senha: ") != senha:
            print(" - As duas não são iguais.")
            continue
        return senha


def usuario(conn, login):
    u = contas.buscar_usuario(conn, login)
    if u is None:
        sys.exit(f"Usuário {login!r} não existe.")
    return u


OPCOES = [("Criar administrador", "criar-admin", False), ("Redefinir senha", "redefinir-senha", True),
          ("Desligar verificação em 2 etapas", "desligar-2fa", True), ("Desbloquear usuário", "desbloquear", True),
          ("Listar usuários", "usuarios", False), ("Conferir o registro de acesso", "verificar-registro", False)]


def menu():
    """Aberto com dois cliques (sem argumentos): pergunta o que fazer."""
    print("Console de emergência do Portal Nexo Ops (só funciona neste computador)")
    print()
    for i, (texto, _, _) in enumerate(OPCOES, 1):
        print(f"  {i}. {texto}")
    print()
    escolha = input("Número da opção (Enter para sair): ").strip()
    if not escolha.isdigit() or not 1 <= int(escolha) <= len(OPCOES):
        return []
    _, comando, pede_usuario = OPCOES[int(escolha) - 1]
    return [comando, input("Usuário: ").strip()] if pede_usuario else [comando]


def main(args):
    conn = banco.conectar()
    if not args:
        args = menu()
        if not args:
            return
    if args[0] in ("-h", "--help", "ajuda"):
        print(__doc__)
        return
    comando = args[0]
    if comando == "criar-admin":
        login = input("Usuário (ex.: gestor): ").strip().lower()
        nome = input("Nome completo: ").strip()
        senha = pedir_senha(login, nome)
        perfil = conn.execute("SELECT id FROM perfis WHERE nome = 'Administrador'").fetchone()[0]
        try:
            contas.criar_usuario(conn, login, nome, perfil, senha, QUEM, trocar_senha=False)
        except ValueError as e:
            sys.exit(str(e))
        registro.registrar(conn, "admin_local", login, "esta máquina", "administrador criado pelo console")
        print(f"Administrador {login} criado. Entre em https://localhost/ e ligue a verificação em 2 etapas "
              "(menu com seu nome > Minha segurança).")
    elif comando == "redefinir-senha":
        u = usuario(conn, args[1])
        contas.definir_senha(conn, u["id"], pedir_senha(u["login"], u["nome"]))
        n = contas.encerrar_sessoes(conn, u["id"], "senha redefinida no console")
        registro.registrar(conn, "admin_local", u["login"], "esta máquina", f"senha redefinida; {n} sessões encerradas")
        print("Senha redefinida.")
    elif comando == "desligar-2fa":
        u = usuario(conn, args[1])
        conn.execute("UPDATE usuarios SET totp_segredo = NULL, totp_ultimo_passo = 0 WHERE id = ?", (u["id"],))
        registro.registrar(conn, "admin_local", u["login"], "esta máquina", "verificação em 2 etapas desligada")
        print("Verificação em 2 etapas desligada. Ligue de novo com o celular novo.")
    elif comando == "desbloquear":
        u = usuario(conn, args[1])
        conn.execute("UPDATE usuarios SET falhas_seguidas = 0, bloqueado_ate = NULL, ativo = 1 WHERE id = ?", (u["id"],))
        registro.registrar(conn, "admin_local", u["login"], "esta máquina", "desbloqueado e ativado")
        print("Desbloqueado.")
    elif comando == "usuarios":
        for u in conn.execute("SELECT u.login, u.nome, p.nome, u.ativo FROM usuarios u JOIN perfis p ON p.id = u.perfil_id"):
            print(f"{u[0]:<20} {u[1]:<30} {u[2]:<15} {'ativo' if u[3] else 'desligado'}")
    elif comando == "verificar-registro":
        total, quebra = registro.verificar(conn)
        print(f"{total} linhas conferidas. " + (f"PROBLEMA na linha {quebra}." if quebra else "Nenhuma alteração."))
    else:
        print(__doc__)


if __name__ == "__main__":
    if sys.argv[1:]:
        main(sys.argv[1:])
    else:  # dois cliques: a janela espera o Enter para não fechar antes de você ler
        try:
            main([])
        except SystemExit as fim:
            if fim.code not in (None, 0):
                print(fim.code)
        except Exception as erro:
            print(f"Erro: {erro}")
        print()
        input("Aperte Enter para fechar.")
