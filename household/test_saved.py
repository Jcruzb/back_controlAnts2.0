from django.contrib.auth.models import User
from django.test import Client
from rest_framework.test import APITestCase

from .models import ReaderDevice, SavedItem, TelegramAccount
from .telegram import handle_update


class SavedFlowTests(APITestCase):
    def setUp(self):
        self.user=User.objects.create_user("reader-owner")
        self.other=User.objects.create_user("other-family")
        self.client.force_authenticate(self.user)
        self.root="/api/household/"
        self.saved=self.root+"saved/"
        self.device=self.root+"reader-devices/"
        self.reader=self.root+"pulguita/"
        self.body={"collection":"party","title":"Tarta","url":"https://instagram.com/reel/demo/?igsh=abc"}

    def test_duplicates_and_family_boundary(self):
        row=self.client.post(self.saved,self.body,format="json").data
        self.assertTrue(row["created"])
        self.assertFalse(self.client.post(self.saved,{**self.body,"url":"https://www.instagram.com/reel/demo/"},format="json").data["created"])
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(self.saved).data,[])
        self.assertEqual(self.client.patch(self.saved+str(row["id"])+"/",{"title":"Otro"}).status_code,404)
        self.assertEqual(self.client.post(self.saved,self.body).status_code,201)

    def test_device_approval_review_replay_and_revocation(self):
        dot=Client()
        self.assertNotContains(dot.get(self.reader),"Guardar una ficha")
        dot.post(self.reader)
        grant=ReaderDevice.objects.get()
        self.assertEqual(self.client.post(self.device,{"code":grant.code}).status_code,200)
        review=dot.post(self.reader,{"collection":"book","title":"El libro","author":"Ana"})
        self.assertContains(review,"Confirmar guardado")
        self.assertFalse(SavedItem.objects.exists())
        token=review.context["token"]
        for _ in range(2):
            self.assertContains(dot.post(self.reader,{"confirm":token},follow=True),"El libro")
        self.assertEqual(SavedItem.objects.count(),1)
        self.assertEqual(dot.post(self.saved,self.body).status_code,403)
        self.client.delete(self.device)
        self.assertNotContains(dot.get(self.reader),"El libro")
        self.assertNotIn("linked",dot.get(self.reader).context)

    def test_telegram_share_and_stale_buttons(self):
        TelegramAccount.objects.create(user=self.user,family=self.user.profile.family,chat_id=77)
        def send(n,text):
            return handle_update({"update_id":n,"message":{"chat":{"type":"private","id":77},"from":{"id":77},"text":text}})
        button=send(1,self.body["url"])[2]["keyboard"][0][0]
        self.assertIn("Guardado en",send(2,button)[1])
        self.assertIn("caducado",send(3,button)[1])
        self.assertIn("Ya lo",send(4,self.body["url"])[1])
