import os
import socket
import sys
import threading
import time

import protocolo

sys.stdout.reconfigure(encoding='utf-8')

DIRETORIO_BASE = os.path.realpath(os.path.join(os.path.dirname(__file__), 'arquivos'))

TIMEOUT_ACCEPT = 1.0
TIMEOUT_CONEXAO = 10.0
TEMPO_DESCARTE = 1.0
LIMITE_NOME = 255
CARACTERES_PROIBIDOS = set('\\:*?"<>|')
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
        self.inicio = time.monotonic()
        self.pedido = ''


def registrar(mensagem):
    with trava_tela:
        if '/.well-known/' not in mensagem:
            print(mensagem, flush=True)


def nome_valido(nome):
    if nome in ('', '.', '..') or len(nome) > LIMITE_NOME or nome.endswith(('.', ' ')):
        return False
    if any(c in CARACTERES_PROIBIDOS or ord(c) < 32 for c in nome):
        return False
    return nome.split('.')[0].strip().upper() not in NOMES_RESERVADOS


def caminho_seguro(segmentos):
    if not all(nome_valido(nome) for nome in segmentos):
        return None
    caminho = os.path.realpath(os.path.join(DIRETORIO_BASE, *segmentos))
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


def contar_clientes():
    with trava_clientes:
        return len(clientes)


def encerrar_com_calma(conexao):
    try:
        conexao.shutdown(socket.SHUT_WR)
        conexao.settimeout(TEMPO_DESCARTE)
        limite = time.monotonic() + TEMPO_DESCARTE
        while time.monotonic() < limite and conexao.recv(protocolo.TAMANHO_BLOCO):
            pass
    except OSError:
        pass


def enviar_erro(cliente, codigo):
    corpo = protocolo.pagina_erro(codigo).encode('utf-8')
    cabecalho = protocolo.montar_cabecalho(codigo, protocolo.TIPO_HTML, len(corpo))
    cliente.conexao.sendall(cabecalho.encode('ascii') + corpo)
    registrar('{} -> {} {}'.format(cliente.pedido or cliente.nome, codigo, protocolo.FRASES[codigo]))
    encerrar_com_calma(cliente.conexao)


def transmitir_arquivo(cliente, caminho, arquivo):
    tamanho = os.fstat(arquivo.fileno()).st_size
    tipo = protocolo.tipo_mime(caminho)
    cabecalho = protocolo.montar_cabecalho(200, tipo, tamanho)
    cliente.conexao.sendall(cabecalho.encode('ascii'))
    restante = tamanho
    while restante > 0:
        bloco = arquivo.read(min(protocolo.TAMANHO_BLOCO, restante))
        if not bloco:
            raise OSError('o arquivo mudou durante o envio')
        cliente.conexao.sendall(bloco)
        restante -= len(bloco)
    duracao = time.monotonic() - cliente.inicio
    registrar('{} -> 200 {} {} bytes ({:.1f} s)'.format(cliente.pedido, tipo, tamanho, duracao))


def enviar_arquivo(cliente, segmentos):
    caminho = caminho_seguro(segmentos)
    if caminho is None:
        alvo = '/' + '/'.join(segmentos)
        registrar('Cliente {} tentou sair da pasta: {!r}'.format(cliente.nome, alvo))
        enviar_erro(cliente, 403)
        return
    if not os.path.isfile(caminho):
        enviar_erro(cliente, 404)
        return
    try:
        arquivo = open(caminho, 'rb')
    except OSError:
        registrar('Não foi possível abrir {!r}'.format(cliente.pedido))
        enviar_erro(cliente, 500)
        return
    with arquivo:
        transmitir_arquivo(cliente, caminho, arquivo)


def responder(cliente):
    try:
        metodo, alvo, _ = protocolo.ler_requisicao(cliente.conexao)
        cliente.pedido = '{} {}'.format(metodo, alvo)
        ativas = contar_clientes()
        registrar('Requisição de {}: {} (ativas: {})'.format(cliente.nome, cliente.pedido, ativas))
        enviar_arquivo(cliente, protocolo.separar_segmentos(alvo))
    except protocolo.ErroProtocolo as erro:
        enviar_erro(cliente, erro.codigo)


def atender_cliente(cliente):
    cliente.conexao.settimeout(TIMEOUT_CONEXAO)
    try:
        responder(cliente)
    except OSError as erro:
        if cliente.pedido:
            registrar('Conexão com {} encerrada: {}'.format(cliente.nome, erro))
    finally:
        remover_cliente(cliente)
        cliente.conexao.close()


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

    registrar('Servidor HTTP escutando na porta {}'.format(porta))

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
