import struct

CMD_SAIR = 1
CMD_ARQUIVO = 2
CMD_CHAT = 3
MSG_META = 4
MSG_DADOS = 5
MSG_SHA = 6
MSG_ERRO = 7
MSG_CHAT = 8

FORMATO_CABECALHO = '!BIQ'
TAMANHO_CABECALHO = struct.calcsize(FORMATO_CABECALHO)

TAMANHO_BLOCO = 32768
MAX_CONTROLE = 4096
MAX_DADOS = TAMANHO_BLOCO
LIMITE_TEXTO = 1000

ERRO_NAO_ENCONTRADO = 'NAO_ENCONTRADO'
ERRO_ACESSO_NEGADO = 'ACESSO_NEGADO'
ERRO_PEDIDO_INVALIDO = 'PEDIDO_INVALIDO'
ERRO_INTERNO = 'ERRO_INTERNO'

TEXTOS_ERRO = {
    ERRO_NAO_ENCONTRADO: 'Arquivo não encontrado',
    ERRO_ACESSO_NEGADO: 'Acesso negado: nome de arquivo não permitido',
    ERRO_PEDIDO_INVALIDO: 'Pedido inválido',
    ERRO_INTERNO: 'Erro interno do servidor',
}


class ErroProtocolo(Exception):
    pass


def receber_completo(conexao, quantidade):
    recebido = bytearray()
    while len(recebido) < quantidade:
        pedaco = conexao.recv(quantidade - len(recebido))
        if not pedaco:
            raise ConnectionError('conexão encerrada pelo outro lado')
        recebido += pedaco
    return bytes(recebido)


def enviar_quadro(conexao, tipo, controle=b'', dados=b''):
    if len(controle) > MAX_CONTROLE or len(dados) > MAX_DADOS:
        raise ErroProtocolo('quadro maior que o permitido')
    cabecalho = struct.pack(FORMATO_CABECALHO, tipo, len(controle), len(dados))
    conexao.sendall(cabecalho + controle + dados)


def receber_quadro(conexao):
    cabecalho = receber_completo(conexao, TAMANHO_CABECALHO)
    tipo, tamanho_controle, tamanho_dados = struct.unpack(FORMATO_CABECALHO, cabecalho)
    if not CMD_SAIR <= tipo <= MSG_CHAT:
        raise ErroProtocolo('tipo de quadro desconhecido: {}'.format(tipo))
    if tamanho_controle > MAX_CONTROLE or tamanho_dados > MAX_DADOS:
        raise ErroProtocolo('tamanho declarado no cabeçalho é maior que o permitido')
    controle = receber_completo(conexao, tamanho_controle)
    dados = receber_completo(conexao, tamanho_dados)
    return tipo, controle, dados


def montar_meta(nome, tamanho):
    return struct.pack('!Q', tamanho) + nome.encode('utf-8')


def ler_meta(controle):
    if len(controle) < 8:
        raise ErroProtocolo('META incompleta')
    tamanho, = struct.unpack('!Q', controle[:8])
    return controle[8:].decode('utf-8', errors='replace'), tamanho


def montar_erro(codigo):
    return '{}\n{}'.format(codigo, TEXTOS_ERRO[codigo]).encode('utf-8')


def ler_erro(controle):
    codigo, _, texto = controle.decode('utf-8', errors='replace').partition('\n')
    return codigo, texto


def montar_chat(origem, texto):
    return '{}\n{}'.format(origem, texto).encode('utf-8')


def ler_chat(controle):
    origem, _, texto = controle.decode('utf-8', errors='replace').partition('\n')
    return origem, texto
