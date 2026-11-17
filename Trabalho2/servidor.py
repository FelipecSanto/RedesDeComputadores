import hashlib
import os
import socket
import sys
import threading

import protocolo

sys.stdout.reconfigure(encoding='utf-8')
sys.stdin.reconfigure(encoding='utf-8')

DIRETORIO_BASE = os.path.realpath(os.path.join(os.path.dirname(__file__), 'arquivos'))

TIMEOUT_ACCEPT = 1.0
LIMITE_NOME = 255
CARACTERES_PROIBIDOS = set('/\\:*?"<>|')
NOMES_RESERVADOS = {'CON', 'PRN', 'AUX', 'NUL'}
NOMES_RESERVADOS.update('COM{}'.format(n) for n in range(1, 10))
NOMES_RESERVADOS.update('LPT{}'.format(n) for n in range(1, 10))

clientes = []
trava_clientes = threading.Lock()
trava_tela = threading.Lock()


class Cliente:
    def __init__(self, conexao, endereco):
        self.conexao = conexao
        self.nome = '{}:{}'.format(endereco[0], endereco[1])
        self.trava_envio = threading.Lock()

    def enviar(self, tipo, controle=b'', dados=b''):
        with self.trava_envio:
            protocolo.enviar_quadro(self.conexao, tipo, controle, dados)


def registrar(mensagem):
    with trava_tela:
        print(mensagem, flush=True)


def caminho_seguro(nome):
    if not nome or len(nome) > LIMITE_NOME or nome.endswith(('.', ' ')):
        return None
    if any(c in CARACTERES_PROIBIDOS or ord(c) < 32 for c in nome):
        return None
    if nome.split('.')[0].strip().upper() in NOMES_RESERVADOS:
        return None
    caminho = os.path.realpath(os.path.join(DIRETORIO_BASE, nome))
    try:
        dentro = os.path.commonpath([DIRETORIO_BASE, caminho]) == DIRETORIO_BASE
    except ValueError:
        return None
    return caminho if dentro else None


def adicionar_cliente(cliente):
    with trava_clientes:
        clientes.append(cliente)


def remover_cliente(cliente):
    with trava_clientes:
        clientes.remove(cliente)


def difundir_chat(origem, texto, remetente=None):
    controle = protocolo.montar_chat(origem, texto)
    with trava_clientes:
        destinos = [c for c in clientes if c is not remetente]
    for destino in destinos:
        try:
            destino.enviar(protocolo.MSG_CHAT, controle)
        except OSError:
            registrar('Não foi possível enviar chat para {}'.format(destino.nome))
    return len(destinos)


def tratar_chat(cliente, controle):
    texto = controle.decode('utf-8', errors='replace')[:protocolo.LIMITE_TEXTO]
    registrar('[Chat] {}: {}'.format(cliente.nome, texto))
    difundir_chat(cliente.nome, texto, remetente=cliente)


def enviar_erro(cliente, codigo):
    cliente.enviar(protocolo.MSG_ERRO, protocolo.montar_erro(codigo))


def transmitir_arquivo(cliente, nome, arquivo):
    tamanho = os.fstat(arquivo.fileno()).st_size
    registrar('Cliente {} baixando {!r} ({} bytes)'.format(cliente.nome, nome, tamanho))
    cliente.enviar(protocolo.MSG_META, protocolo.montar_meta(nome, tamanho))
    sha256 = hashlib.sha256()
    while True:
        bloco = arquivo.read(protocolo.TAMANHO_BLOCO)
        if not bloco:
            break
        sha256.update(bloco)
        cliente.enviar(protocolo.MSG_DADOS, b'', bloco)
    resumo = sha256.hexdigest()
    cliente.enviar(protocolo.MSG_SHA, resumo.encode('ascii'))
    registrar('Cliente {} recebeu {!r} (SHA-256 {})'.format(cliente.nome, nome, resumo))


def enviar_arquivo(cliente, nome):
    caminho = caminho_seguro(nome)
    if caminho is None:
        registrar('Cliente {} tentou sair da pasta: {!r}'.format(cliente.nome, nome))
        enviar_erro(cliente, protocolo.ERRO_ACESSO_NEGADO)
        return
    if not os.path.isfile(caminho):
        registrar('Cliente {} pediu arquivo inexistente: {!r}'.format(cliente.nome, nome))
        enviar_erro(cliente, protocolo.ERRO_NAO_ENCONTRADO)
        return
    try:
        arquivo = open(caminho, 'rb')
    except OSError:
        registrar('Não foi possível abrir {!r}'.format(nome))
        enviar_erro(cliente, protocolo.ERRO_INTERNO)
        return
    with arquivo:
        transmitir_arquivo(cliente, nome, arquivo)


def atender_cliente(cliente):
    registrar('Cliente conectado: {}'.format(cliente.nome))
    try:
        while True:
            tipo, controle, _ = protocolo.receber_quadro(cliente.conexao)
            if tipo == protocolo.CMD_SAIR:
                break
            elif tipo == protocolo.CMD_ARQUIVO:
                enviar_arquivo(cliente, controle.decode('utf-8', errors='replace'))
            elif tipo == protocolo.CMD_CHAT:
                tratar_chat(cliente, controle)
            else:
                enviar_erro(cliente, protocolo.ERRO_PEDIDO_INVALIDO)
    except (OSError, protocolo.ErroProtocolo) as erro:
        registrar('Conexão com {} encerrada: {}'.format(cliente.nome, erro))
    finally:
        remover_cliente(cliente)
        cliente.conexao.close()
        registrar('Cliente desconectado: {}'.format(cliente.nome))


def ler_console():
    while True:
        try:
            texto = input()
        except EOFError:
            return
        if texto.strip():
            if difundir_chat('servidor', texto[:protocolo.LIMITE_TEXTO]) == 0:
                registrar('Nenhum cliente conectado para receber a mensagem')


def abrir_servidor(porta):
    servidor = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    servidor.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    servidor.bind(('', porta))
    servidor.listen()
    servidor.settimeout(TIMEOUT_ACCEPT)
    return servidor


def encerrar(servidor):
    with trava_clientes:
        restantes = list(clientes)
    for cliente in restantes:
        cliente.conexao.close()
    servidor.close()


def main():
    if len(sys.argv) != 2:
        print('Uso: python servidor.py <porta>')
        sys.exit(1)

    try:
        porta = int(sys.argv[1])
    except ValueError:
        print('Porta inválida, informe um número inteiro')
        sys.exit(1)

    if porta <= 1024 or porta > 65535:
        print('Porta deve estar entre 1025 e 65535')
        sys.exit(1)

    os.makedirs(DIRETORIO_BASE, exist_ok=True)

    try:
        servidor = abrir_servidor(porta)
    except OSError as erro:
        print('Não foi possível abrir a porta {}: {}'.format(porta, erro))
        sys.exit(1)

    registrar('Servidor escutando na porta {}'.format(porta))
    registrar('Digite uma mensagem e Enter para enviar chat a todos os clientes')
    threading.Thread(target=ler_console, daemon=True).start()

    try:
        while True:
            try:
                conexao, endereco = servidor.accept()
            except (socket.timeout, ConnectionError):
                pass
            else:
                cliente = Cliente(conexao, endereco)
                adicionar_cliente(cliente)
                threading.Thread(target=atender_cliente, args=(cliente,), daemon=True).start()
    except KeyboardInterrupt:
        registrar('Servidor encerrando')
    finally:
        encerrar(servidor)


if __name__ == '__main__':
    main()
