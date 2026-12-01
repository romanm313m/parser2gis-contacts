"""Константы проекта.

Здесь же живёт главное правило проекта: маркер отсутствующего значения.
"""

from __future__ import annotations

#: Маркер отсутствующего значения. Используется для поля ``website``
#: и для прочих строковых полей, где значение может отсутствовать.
#: Категорически запрещено использовать ``None`` / ``null`` / ``""`` / ``"N/A"``.
EMPTY_VALUE = '-'

#: Имена полей, которые всегда присутствуют в записи и в выгрузке.
#:
#: Значение поля может быть пустым (для ``phones`` — пустой список, для
#: ``telegram`` / ``max`` — прочерк), но само поле в выгрузке есть всегда.
REQUIRED_FIELDS = ('name', 'address', 'phones', 'telegram', 'max', 'website')

#: Домены социальных сетей и мессенджеров.
#:
#: 2GIS иногда отдаёт ссылку на профиль в мессенджере с типом контакта
#: ``website``. Такие ссылки не являются сайтом предприятия, поэтому
#: они отбрасываются и в поле ``website`` не попадают.
SOCIAL_HOSTS = frozenset({
    'vk.com',
    'vk.ru',
    'vkontakte.ru',
    't.me',
    'telegram.me',
    'telegram.org',
    'telegram.dog',
    'facebook.com',
    'fb.com',
    'instagram.com',
    'twitter.com',
    'x.com',
    'ok.ru',
    'odnoklassniki.ru',
    'youtube.com',
    'youtu.be',
    'tiktok.com',
    'wa.me',
    'api.whatsapp.com',
    'whatsapp.com',
    'viber.com',
    'linkedin.com',
    'max.ru',
    'dzen.ru',
    'livejournal.com',
    'pinterest.com',
    'discord.com',
    'discord.gg',
    'twitch.tv',
    'flickr.com',
    'rutube.ru',
    'my.mail.ru',
    'zen.yandex.ru',
    'link.2gis.ru',
    'link.2gis.com',
})

#: Схемы, которые не могут быть адресом сайта предприятия.
NON_WEB_SCHEMES = frozenset({'mailto', 'tel', 'javascript', 'data', 'ftp', 'file', 'sms'})

#: Домены мессенджера Telegram.
#:
#: Ссылки на Telegram попадают в отдельное поле ``telegram`` и никогда
#: не считаются сайтом предприятия.
TELEGRAM_HOSTS = frozenset({
    't.me',
    'telegram.me',
    'telegram.org',
    'telegram.dog',
})

#: Домены мессенджера MAX (VK).
#:
#: Ссылки на MAX попадают в отдельное поле ``max`` и никогда не считаются
#: сайтом предприятия.
MAX_HOSTS = frozenset({
    'max.ru',
    'web.max.ru',
})

#: Домен 2GIS по умолчанию.
DEFAULT_DOMAIN = 'ru'
