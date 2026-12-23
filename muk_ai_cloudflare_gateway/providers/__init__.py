from odoo.addons.muk_ai.providers import REGISTRY

from . import web_search
from .cloudflare import CloudflareProvider

REGISTRY[CloudflareProvider.name] = CloudflareProvider
