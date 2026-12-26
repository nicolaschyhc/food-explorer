"""產生推播通知（Web Push）用的 VAPID 金鑰，只要跑一次。

用法：python tools/make_vapid_keys.py
把印出來的兩行貼進 .env（本機和 PythonAnywhere 各自的 .env 都要貼同一組）。

⚠️ 金鑰換掉之後，所有人已開啟的通知都會失效，要重新到個人資料頁開啟，所以產生一次就好。
⚠️ VAPID_PRIVATE_KEY 是機密，不要 commit、不要貼到群組。

新觀念：VAPID 用的是「橢圓曲線（P-256）」金鑰，一把公鑰、一把私鑰。
伺服器用私鑰簽名，推播服務用公鑰檢查，確定推播真的是我們送的。
"""
import base64

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec


def b64url(data):
    """轉成 base64url（網址安全的 base64，去掉結尾的 =），瀏覽器和 pywebpush 都用這種格式。"""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def main():
    private_key = ec.generate_private_key(ec.SECP256R1())
    # 私鑰：32 位元組的數字
    private_raw = private_key.private_numbers().private_value.to_bytes(32, "big")
    # 公鑰：65 位元組（未壓縮格式），瀏覽器的 applicationServerKey 要這種
    public_raw = private_key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    print("# 貼進 .env：")
    print(f"VAPID_PUBLIC_KEY={b64url(public_raw)}")
    print(f"VAPID_PRIVATE_KEY={b64url(private_raw)}")
    print("VAPID_SUBJECT=mailto:你們的聯絡信箱")


if __name__ == "__main__":
    main()
