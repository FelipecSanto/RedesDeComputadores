import hashlib
import os
import queue
import socket
import sys
import threading
import time

import protocolo

sys.stdout.reconfigure(encoding='utf-8')
sys.stdin.reconfigure(encoding='utf-8')

DIRETORIO_DOWNLOADS = os.path.realpath(os.path.join(os.path.dirname(__file__), 'downloads'))

TIMEOUT_RESPOSTA = 15.0
LIMITE_FILA = 32
TENTATIVAS_GRAVACAO = 10
PAUSA_GRAVACAO = 0.1
LIMITE_NOME = 255
CARACTERES_PROIBIDOS = set('/\\:*?"<>|')
NOMES_RESERVADOS = {'CON', 'PRN', 'AUX', 'NUL'}
NOMES_RESERVADOS.update('COM{}'.format(n) for n in range(1, 10))
NOMES_RESERVADOS.update('LPT{}'.format(n) for n in range(1, 10))

fila_respostas = queue.Queue(maxsize=LIMITE_FILA)
conectado = threading.Event()
trava_tela = threading.Lock()
pergunta_atual = ''


class TransferenciaInterrompida(Exception):
    pass


def mostrar(texto):
    with trava_tela:
        print('\n' + texto, flush=True)
        if pergunta_atual:
            print(pergunta_atual, end='', flush=True)


def pedir(pergunta):
    global pergunta_atual
    with trava_tela:
        pergunta_atual = pergunta
        print(pergunta, end='', flush=True)
    try:
        return input()
    except EOFError:
        return None
    finally:
        with trava_tela:
            pergunta_atual = ''


def caminho_download(nome):
    if not nome or len(nome) > LIMITE_NOME or nome.endswith(('.', ' ')):
        return None
    if any(c in CARACTERES_PROIBIDOS or ord(c) < 32 for c in nome):
        return None
    if nome.split('.')[0].strip().upper() in NOMES_RESERVADOS:
        return None
    caminho = os.path.realpath(os.path.join(DIRETORIO_DOWNLOADS, nome))
    try:
        dentro = os.path.commonpath([DIRETORIO_DOWNLOADS, caminho]) == DIRETORIO_DOWNLOADS
    except ValueError:
        return None
    return caminho if dentro else None


def receber_tudo(conexao):
    try:
        while True:
            tipo, controle, dados = protocolo.receber_quadro(conexao)
            if tipo == protocolo.MSG_CHAT:
                origem, texto = protocolo.ler_chat(controle)
                mostrar('[Chat] {}: {}'.format(origem, texto))
            else:
                fila_respostas.put((tipo, controle, dados))
    except (OSError, protocolo.ErroProtocolo) as erro:
        if conectado.is_set():
            mostrar('Conexão com o servidor encerrada ({}). Pressione Enter para sair.'.format(erro))
    finally:
        conectado.clear()
        fila_respostas.put(None)


def aguardar_resposta():
    try:
        quadro = fila_respostas.get(timeout=TIMEOUT_RESPOSTA)
    except queue.Empty:
        raise ConnectionError('o servidor não respondeu em {:.0f} segundos'.format(TIMEOUT_RESPOSTA))
    if quadro is None:
        raise TransferenciaInterrompida('conexão com o servidor perdida')
    return quadro


def receber_corpo(arquivo):
    sha256 = hashlib.sha256()
    total = 0
    while True:
        tipo, controle, dados = aguardar_resposta()
        if tipo == protocolo.MSG_DADOS:
            arquivo.write(dados)
            sha256.update(dados)
            total += len(dados)
        elif tipo == protocolo.MSG_SHA:
            return sha256.hexdigest(), controle.decode('ascii', errors='replace'), total
        elif tipo == protocolo.MSG_ERRO:
            raise TransferenciaInterrompida('erro do servidor [{}]'.format(protocolo.ler_erro(controle)[0]))
        else:
            raise TransferenciaInterrompida('quadro inesperado durante a transferência')


def publicar(parcial, destino):
    for _ in range(TENTATIVAS_GRAVACAO):
        try:
            os.replace(parcial, destino)
            return
        except PermissionError:
            time.sleep(PAUSA_GRAVACAO)
    raise TransferenciaInterrompida('não foi possível gravar o arquivo (em uso ou sem permissão)')


def baixar_arquivo(conexao, nome):
    protocolo.enviar_quadro(conexao, protocolo.CMD_ARQUIVO, nome.encode('utf-8'))
    tipo, controle, _ = aguardar_resposta()
    if tipo == protocolo.MSG_ERRO:
        codigo, texto = protocolo.ler_erro(controle)
        mostrar('Erro do servidor [{}]: {}'.format(codigo, texto))
        return
    if tipo != protocolo.MSG_META:
        mostrar('Resposta inesperada do servidor')
        return

    nome_remoto, tamanho = protocolo.ler_meta(controle)
    destino = caminho_download(nome_remoto)
    if destino is None:
        mostrar('O servidor enviou um nome de arquivo inseguro, encerrando a conexão')
        encerrar_conexao(conexao)
        return

    mostrar('Recebendo {!r} ({} bytes)'.format(nome_remoto, tamanho))
    parcial = '{}.{}.parcial'.format(destino, os.getpid())
    try:
        with open(parcial, 'wb') as arquivo:
            sha_local, sha_servidor, total = receber_corpo(arquivo)
        mostrar('SHA-256 do servidor: {}\nSHA-256 calculado:   {}'.format(sha_servidor, sha_local))
        integro = sha_local == sha_servidor and total == tamanho
        if integro:
            publicar(parcial, destino)
    finally:
        if os.path.exists(parcial):
            os.remove(parcial)

    if integro:
        mostrar('INTEGRIDADE OK: downloads/{} ({} bytes)'.format(nome_remoto, total))
    else:
        mostrar('FALHA DE INTEGRIDADE: arquivo descartado ({} bytes recebidos)'.format(total))


def conversar(conexao):
    mostrar('Modo chat: digite uma mensagem e tecle Enter para enviar; Enter sem texto volta ao menu')
    while conectado.is_set():
        texto = pedir('Digite a mensagem: ')
        if not texto or not texto.strip():
            return
        mensagem = texto.strip()[:protocolo.LIMITE_TEXTO]
        protocolo.enviar_quadro(conexao, protocolo.CMD_CHAT, mensagem.encode('utf-8'))


def encerrar_conexao(conexao):
    conectado.clear()
    try:
        conexao.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    conexao.close()


def menu(conexao):
    while conectado.is_set():
        mostrar('MENU\n  1 - Arquivo\n  2 - Chat\n  0 - Sair')
        opcao = pedir('Escolha o número de uma das opções: ')
        if opcao is None or opcao.strip() == '0':
            return
        try:
            if opcao.strip() == '1':
                nome = pedir('Digite o nome do arquivo: ')
                if nome:
                    baixar_arquivo(conexao, nome)
            elif opcao.strip() == '2':
                conversar(conexao)
            elif conectado.is_set():
                mostrar('Opção inválida')
        except (TransferenciaInterrompida, protocolo.ErroProtocolo) as erro:
            mostrar('Transferência interrompida: {}'.format(erro))
        except OSError as erro:
            mostrar('Erro de conexão ou de arquivo: {}'.format(erro))
            encerrar_conexao(conexao)


def main():
    if len(sys.argv) != 3:
        print('Uso: python cliente.py <ip_servidor> <porta_servidor>')
        sys.exit(1)

    ip_servidor = sys.argv[1]

    try:
        porta_servidor = int(sys.argv[2])
    except ValueError:
        print('Porta inválida, informe um número inteiro')
        sys.exit(1)

    os.makedirs(DIRETORIO_DOWNLOADS, exist_ok=True)

    conexao = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        conexao.connect((ip_servidor, porta_servidor))
    except OSError as erro:
        print('Não foi possível conectar a {}:{}: {}'.format(ip_servidor, porta_servidor, erro))
        sys.exit(1)

    conectado.set()
    threading.Thread(target=receber_tudo, args=(conexao,), daemon=True).start()
    mostrar('Conectado a {}:{}'.format(ip_servidor, porta_servidor))

    try:
        menu(conexao)
    except KeyboardInterrupt:
        mostrar('Interrompido pelo usuário')

    saida_voluntaria = conectado.is_set()
    try:
        protocolo.enviar_quadro(conexao, protocolo.CMD_SAIR)
    except OSError:
        pass
    encerrar_conexao(conexao)
    if saida_voluntaria:
        mostrar('Conexão encerrada')


if __name__ == '__main__':
    main()
