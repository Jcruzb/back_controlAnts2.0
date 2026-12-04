"""Pair a browser for household queries without granting a ControlAnts login."""
import hashlib
import secrets
from datetime import timedelta

from django.core import signing
from django.core.cache import cache
from django.shortcuts import redirect
from .shopping import lock_family
from .saved import SavedSerializer, store_item
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import F, Q
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .models import Product, ReaderDevice, SavedItem, Task
from .views import family_for

COOKIE = "controlants_reader"
PATH = "/api/household/pulguita/"


@api_view(["GET","POST","DELETE"])
@transaction.atomic
def devices(request):
    family = family_for(request.user)
    current = ReaderDevice.objects.filter(user=request.user,family=family,expires__gt=timezone.now())
    if request.method == "GET":
        return Response({"connected":current.exists()})
    lock_family(family)
    if request.method == "DELETE":
        current.delete()
        return Response(status=204)
    limit = "reader-pair-"+str(request.user.pk)
    if cache.get(limit,0)>=10:
        return Response({"detail":"Espera diez minutos antes de volver a intentarlo."},status=429)
    code = str(request.data.get("code","")).strip().upper()
    device = ReaderDevice.objects.select_for_update(of=("self",)).filter(code=code,user=None,expires__gt=timezone.now()).first() if code else None
    if not device:
        cache.set(limit,cache.get(limit,0)+1,600)
        return Response({"detail":"Código incorrecto o caducado."},status=400)
    current.delete()
    device.user=request.user
    device.family=family
    device.code=None
    device.expires=timezone.now()+timedelta(days=30)
    device.save()
    return Response({"connected":True})


@never_cache
@csrf_protect
@require_http_methods(["GET","POST"])
def reader(request):
    now=timezone.now()
    raw=request.COOKIES.get(COOKIE,"")
    device=ReaderDevice.objects.filter(digest=hashlib.sha256(raw.encode()).hexdigest(),expires__gt=now).first() if raw else None
    if request.method=="POST" and not device:
        key="reader-start-"+str(request.META.get("REMOTE_ADDR"))
        if cache.get(key,0)>=50:
            return render(request,"household/reader.html",{"limited":True},status=429)
        cache.set(key,cache.get(key,0)+1,600)
        ReaderDevice.objects.filter(expires__lte=now).delete()
        raw=secrets.token_urlsafe(32)
        device=ReaderDevice.objects.create(digest=hashlib.sha256(raw.encode()).hexdigest(),code=secrets.token_hex(5).upper(),expires=now+timedelta(minutes=10))
        response=render(request,"household/reader.html",{"code":device.code})
        response.set_cookie(COOKIE,raw,30*86400,path=PATH,secure=not request.get_host().split(":")[0] in ("localhost","127.0.0.1"),httponly=True,samesite="Strict")
        return response
    if not device or not device.user_id:
        return render(request,"household/reader.html",{"code":getattr(device,"code",None)})
    if not ReaderDevice.objects.filter(pk=device.pk,user__is_active=True,user__profile__family_id=F("family_id")).exists():
        return render(request,"household/reader.html",status=403)
    if request.method == "POST":
        ctx = {"editor":True,"groups":SavedItem.Collection.choices,"values":request.POST}
        if "confirm" in request.POST:
            try:
                payload=signing.loads(request.POST["confirm"],salt="home-reader-save",max_age=600)
                if payload["device"]!=device.pk:
                    raise signing.BadSignature()
                with transaction.atomic():
                    lock_family(device.family)
                    grant=ReaderDevice.objects.select_for_update(of=("self",)).get(pk=device.pk,user__is_active=True,user__profile__family_id=F("family_id"),expires__gt=timezone.now())
                    # A URL or a book title can be confirmed repeatedly after an interrupted response.
                    candidate=payload["body"]
                    row=None
                    if not candidate.get("url"):
                        row=SavedItem.objects.filter(family=grant.family,collection=candidate["collection"],title__iexact=candidate["title"],author__iexact=candidate.get("author","")).first()
                    if not row:
                        row,_=store_item(grant.user,grant.family,candidate)
                return redirect(PATH+"?tipo=guardados&item="+str(row.pk))
            except (signing.BadSignature,ReaderDevice.DoesNotExist):
                ctx["error"]="La confirmación ha caducado. Vuelve a revisar la ficha."
        else:
            body={k:request.POST.get(k,"").strip() for k in ("collection","title","url","notes","author")}
            ser=SavedSerializer(data=body)
            if ser.is_valid():
                ctx["review"]=body
                ctx["label"]=dict(SavedItem.Collection.choices)[body["collection"]]
                ctx["token"]=signing.dumps({"device":device.pk,"body":ser.validated_data},salt="home-reader-save")
            else:
                ctx["error"]="Revisa los campos: "+", ".join(ser.errors)
        return render(request,"household/reader.html",ctx)
    if request.GET.get("nuevo")=="1":
        return render(request,"household/reader.html",{"editor":True,"groups":SavedItem.Collection.choices})
    kind=request.GET.get("tipo","guardados")
    q=request.GET.get("q","").strip()[:150]
    group=request.GET.get("coleccion","")
    family=device.family_id
    if kind=="tareas":
        rows=Task.objects.filter(family_id=family,assignee_id=device.user_id,title__icontains=q).exclude(state="done").values("title","state","remind_at")
    elif kind in ("compra","inventario"):
        rows=Product.objects.filter(family_id=family,name__icontains=q)
        rows=(rows.filter(wanted__gt=0) if kind=="compra" else rows.filter(stock__gt=0)).values("name","unit","wanted","stock","location")
    else:
        kind="guardados"
        rows=SavedItem.objects.filter(family_id=family).filter(Q(title__icontains=q)|Q(author__icontains=q)|Q(notes__icontains=q)|Q(ingredients__icontains=q))
        item=request.GET.get("item","")
        if item.isascii() and item.isdigit() and len(item)<19:
            rows=rows.filter(pk=int(item))
        if group:
            rows=rows.filter(collection=group)
        rows=rows.values("id","collection","title","notes","author","ingredients","egg","kiwi","url","status")
    page=Paginator(rows,30).get_page(request.GET.get("page"))
    query=request.GET.copy()
    query.pop("page",None)
    return render(request,"household/reader.html",{"linked":True,"kind":kind,"q":q,"group":group,"groups":SavedItem.Collection.choices,"page":page,"query":query.urlencode()})
