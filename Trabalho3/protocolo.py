import os
import time

TAMANHO_BLOCO = 32768
LIMITE_CABECALHO = 8192
FIM_CABECALHO = b'\r\n\r\n'
SERVIDOR = 'MeuServidorSocket/1.0'
VERSOES_ACEITAS = ('HTTP/1.0', 'HTTP/1.1')
DIGITOS_HEX = '0123456789abcdefABCDEF'
DIAS = ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')
MESES = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')

TIPO_HTML = 'text/html; charset=utf-8'
TIPO_PADRAO = 'application/octet-stream'

TIPOS_MIME = {
    '.html': TIPO_HTML,
    '.htm': TIPO_HTML,
    '.css': 'text/css; charset=utf-8',
    '.js': 'text/javascript; charset=utf-8',
    '.txt': 'text/plain; charset=utf-8',
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.png': 'image/png',
    '.gif': 'image/gif',
    '.ico': 'image/x-icon',
    '.svg': 'image/svg+xml',
    '.pdf': 'application/pdf',
}

FRASES = {
    200: 'OK',
    400: 'Bad Request',
    403: 'Forbidden',
    404: 'Not Found',
    405: 'Method Not Allowed',
    431: 'Request Header Fields Too Large',
    500: 'Internal Server Error',
    505: 'HTTP Version Not Supported',
}

MENSAGENS = {
    400: 'A requisição não pôde ser entendida pelo servidor.',
    403: 'O servidor recusou o caminho pedido.',
    404: 'O arquivo pedido não foi encontrado neste servidor.',
    405: 'Este servidor só aceita o método GET.',
    431: 'O cabeçalho da requisição é grande demais.',
    500: 'O servidor não conseguiu ler o arquivo pedido.',
    505: 'Este servidor só aceita HTTP/1.0 e HTTP/1.1.',
}

PAGINA_ERRO = (
    '<!DOCTYPE html>\n'
    '<html lang="pt-BR">\n'
    '<head><meta charset="utf-8"><title>{codigo} {frase}</title></head>\n'
    '<body style="font-family: sans-serif; text-align: center; margin-top: 10%">\n'
    '<h1>Erro {codigo}</h1>\n'
    '<h2>{frase}</h2>\n'
    '<p>{mensagem}</p>\n'
    '</body>\n'
    '</html>\n'
)


class ErroProtocolo(Exception):
    def __init__(self, codigo):
        self.codigo = codigo


def receber_cabecalho(conexao):
    recebido = b''
    while FIM_CABECALHO not in recebido:
        pedaco = conexao.recv(LIMITE_CABECALHO)
        if not pedaco:
            raise ConnectionError('conexão encerrada pelo outro lado')
        recebido += pedaco
        if len(recebido) > LIMITE_CABECALHO:
            raise ErroProtocolo(431)
    return recebido.split(FIM_CABECALHO, 1)[0]


def ler_cabecalhos(linhas):
    cabecalhos = {}
    for linha in linhas:
        nome, separador, valor = linha.partition(':')
        if not separador or not nome or nome != nome.strip():
            raise ErroProtocolo(400)
        cabecalhos[nome.lower()] = valor.strip()
    return cabecalhos


def ler_requisicao(conexao):
    linhas = receber_cabecalho(conexao).decode('latin-1').split('\r\n')
    campos = linhas[0].split(' ')
    if len(campos) != 3 or not campos[2].startswith('HTTP/'):
        raise ErroProtocolo(400)
    metodo, alvo, versao = campos
    cabecalhos = ler_cabecalhos(linhas[1:])
    if versao not in VERSOES_ACEITAS:
        raise ErroProtocolo(505)
    if versao == 'HTTP/1.1' and 'host' not in cabecalhos:
        raise ErroProtocolo(400)
    if metodo != 'GET':
        raise ErroProtocolo(405)
    return metodo, alvo, cabecalhos


def decodificar_percentual(texto):
    partes = texto.split('%')
    bruto = bytearray(partes[0].encode('latin-1'))
    for parte in partes[1:]:
        if len(parte) < 2 or parte[0] not in DIGITOS_HEX or parte[1] not in DIGITOS_HEX:
            raise ErroProtocolo(400)
        bruto.append(int(parte[:2], 16))
        bruto += parte[2:].encode('latin-1')
    try:
        return bruto.decode('utf-8')
    except UnicodeDecodeError:
        raise ErroProtocolo(400)


def separar_segmentos(alvo):
    if not alvo.startswith('/'):
        raise ErroProtocolo(400)
    caminho = alvo.split('?', 1)[0]
    if caminho == '/':
        caminho = '/index.html'
    return decodificar_percentual(caminho).split('/')[1:]


def tipo_mime(caminho):
    extensao = os.path.splitext(caminho)[1].lower()
    return TIPOS_MIME.get(extensao, TIPO_PADRAO)


def data_http():
    t = time.gmtime()
    data = '{}, {:02d} {} {}'.format(DIAS[t.tm_wday], t.tm_mday, MESES[t.tm_mon - 1], t.tm_year)
    return '{} {:02d}:{:02d}:{:02d} GMT'.format(data, t.tm_hour, t.tm_min, t.tm_sec)


def montar_cabecalho(codigo, tipo, tamanho):
    linhas = [
        'HTTP/1.1 {} {}'.format(codigo, FRASES[codigo]),
        'Date: {}'.format(data_http()),
        'Server: {}'.format(SERVIDOR),
        'Content-Type: {}'.format(tipo),
        'Content-Length: {}'.format(tamanho),
        'Connection: close',
    ]
    if codigo == 405:
        linhas.append('Allow: GET')
    return '\r\n'.join(linhas) + '\r\n\r\n'


def pagina_erro(codigo):
    return PAGINA_ERRO.format(codigo=codigo, frase=FRASES[codigo], mensagem=MENSAGENS[codigo])
