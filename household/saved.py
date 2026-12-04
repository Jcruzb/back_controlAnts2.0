import os
import re
import secrets
from datetime import timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from django.db import transaction
from django.utils import timezone
from rest_framework import serializers, mixins
from rest_framework.response import Response

from .models import SavedItem, SavePrompt
from .shopping import lock_family
from .views import HouseholdCollection, family_for

STATES = {"party": ("saved","favorite","chosen"), "book": ("saved","reading","read"),
          "food": ("saved","favorite","tried"), "joy": ("saved","favorite","tried")}


def clean_url(value):
    try:
        parts = urlsplit(value)
        if parts.scheme not in ("https","http") or not parts.hostname or parts.username or parts.password:
            raise ValueError()
        host = parts.hostname.lower()
        if host in {"www.instagram.com","instagram.com"}:
            host = "www.instagram.com"
            if re.fullmatch(r"/(?:reel|p|tv)/[\w-]+/?", parts.path):
                return "https://www.instagram.com" + parts.path.rstrip("/") + "/"
        netloc = parts.netloc.lower()
        pairs = [(k,v) for k,v in parse_qsl(parts.query,keep_blank_values=True) if not k.startswith("utm_") and k not in ("fbclid","igsh","igshid")]
        return urlunsplit((parts.scheme,netloc,parts.path,urlencode(pairs),parts.fragment))
    except ValueError:
        raise serializers.ValidationError("Introduce un enlace http o https válido.")


class SavedSerializer(serializers.ModelSerializer):
    saved_by_name = serializers.SerializerMethodField()
    egg = serializers.ChoiceField(choices=["unknown","contains","absent"], required=False)
    kiwi = serializers.ChoiceField(choices=["unknown","contains","absent"], required=False)

    class Meta:
        model = SavedItem
        fields = ["id","collection","title","url","notes","author","ingredients","egg","kiwi","status","saved_by_name"]

    def get_saved_by_name(self,row):
        return (row.saved_by.get_full_name() or row.saved_by.username) if row.saved_by else ""

    def validate_url(self,value):
        return clean_url(value) if value else ""

    def validate(self,attrs):
        kind = attrs.get("collection",getattr(self.instance,"collection",""))
        state = attrs.get("status",getattr(self.instance,"status","saved"))
        if state not in STATES.get(kind,()):
            raise serializers.ValidationError({"status":"Estado no válido para esta colección."})
        return attrs


@transaction.atomic
def store_item(user,family,body):
    serializer = SavedSerializer(data=body)
    serializer.is_valid(raise_exception=True)
    lock_family(family)
    url = serializer.validated_data.get("url")
    if url:
        found = SavedItem.objects.filter(family=family,url=url).first()
        if found:
            return found, False
    return serializer.save(family=family,saved_by=user), True


class Saved(mixins.RetrieveModelMixin,mixins.DestroyModelMixin,HouseholdCollection):
    serializer_class = SavedSerializer
    http_method_names = ["get","post","patch","delete","head","options"]

    def get_queryset(self):
        return super().get_queryset().select_related("saved_by")

    def create(self,request):
        row,created = store_item(request.user,family_for(request.user),request.data)
        return Response({**SavedSerializer(row).data,"created":created},status=201 if created else 200)

    def perform_update(self,serializer):
        url = serializer.validated_data.get("url")
        if url and self.get_queryset().filter(url=url).exclude(pk=serializer.instance.pk).exists():
            raise serializers.ValidationError({"url":"Este enlace ya está guardado en tu hogar."})
        serializer.save()


def telegram_saved(account,message):
    text = (message.get("text") or message.get("caption") or "").strip()
    origin = os.environ.get("CONTROLANTS_WEB_URL","https://juancarloscruz.tech").rstrip("/")
    home_url = origin+"/household?section=guardados"
    if text == "Guardados":
        return "Envíame el enlace y elige una colección.", {"inline_keyboard":[[{"text":"Ver guardados","url":home_url}]]}
    choice = re.fullmatch(r"(.+) · G([a-f0-9]{8})",text)
    if choice:
        prompt = SavePrompt.objects.select_for_update().filter(account=account,family=account.family,nonce=choice[2],expires__gt=timezone.now()).first()
        kind = next((k for k,label in SavedItem.Collection.choices if label==choice[1]),None)
        if not prompt or not kind:
            return "Esa selección ha caducado. Reenvía el enlace.",None
        row,created=store_item(account.user,account.family,{"url":prompt.url,"title":prompt.title,"collection":kind})
        prompt.delete()
        return ("Guardado en " if created else "Ya estaba en ")+row.get_collection_display()+".", {"inline_keyboard":[[{"text":"Abrir ficha","url":home_url+"&item="+str(row.pk)}]]}
    match = re.search(r"https?://[^\s<>]+",text)
    embedded=next((e.get("url") for e in message.get("entities",[])+message.get("caption_entities",[]) if e.get("type")=="text_link"),None)
    if not match and not embedded:
        return None
    raw = match.group().rstrip(".,;)") if match else embedded
    url = serializers.URLField(max_length=1500).run_validation(raw)
    url = clean_url(url)
    found = SavedItem.objects.filter(family=account.family,url=url).first()
    if found:
        return "Ya lo tenéis en "+found.get_collection_display()+".", {"inline_keyboard":[[{"text":found.title,"url":home_url+"&item="+str(found.pk)}]]}
    title = ((text[:match.start()]+" "+text[match.end():]) if match else text).strip()[:180] or "Enlace de "+urlsplit(url).hostname
    nonce=secrets.token_hex(4)
    SavePrompt.objects.update_or_create(account=account,defaults={"family":account.family,"url":url,"title":title,"nonce":nonce,"expires":timezone.now()+timedelta(minutes=30)})
    return "¿Dónde guardamos «"+title+"»?", {"keyboard":[[label+" · G"+nonce] for _,label in SavedItem.Collection.choices]+[["Menú"]],"resize_keyboard":True}
