import os
import json
import time
import subprocess
import customtkinter as ctk
from tkinter import messagebox
import steam_totp
import pyautogui
import sys
import winreg
import shutil
import urllib.request
import threading
from PIL import Image, ImageTk
import io

# --- CONFIGURATION ---
STEAM_API_KEY = "" # Get from https://steamcommunity.com/dev/apikey
STEAM_PATH = r"C:\Program Files (x86)\Steam\steam.exe"
STEAM_USERDATA = r"C:\Program Files (x86)\Steam\userdata"
STEAM_CONFIG_VDF = r"C:\Program Files (x86)\Steam\config\loginusers.vdf"
ACCOUNTS_FILE = "accounts.json"
MAFILES_DIR = "mafiles"
IGNORE_FILE = "ignore_folders.txt"
INVENTORY_FILE = "inventory.json"

# --- CS2 CASES ---
CASES = [
    {"name": "Kilowatt Case", "hash": "Kilowatt%20Case", "image_url": "https://api.steamapis.com/image/item/730/Kilowatt%20Case"},
    {"name": "Dreams & Nightmares Case", "hash": "Dreams%20%26%20Nightmares%20Case", "image_url": "https://api.steamapis.com/image/item/730/Dreams%20%26%20Nightmares%20Case"},
    {"name": "Recoil Case", "hash": "Recoil%20Case", "image_url": "https://api.steamapis.com/image/item/730/Recoil%20Case"},
    {"name": "Revolution Case", "hash": "Revolution%20Case", "image_url": "https://api.steamapis.com/image/item/730/Revolution%20Case"},
    {"name": "Fracture Case", "hash": "Fracture%20Case", "image_url": "https://api.steamapis.com/image/item/730/Fracture%20Case"},
    {"name": "Sealed Genesis Terminal", "hash": "Sealed%20Genesis%20Terminal", "image_url": "https://api.steamapis.com/image/item/730/Sealed%20Genesis%20Terminal"},
    {"name": "Sealed Dead Hand Terminal", "hash": "Sealed%20Dead%20Hand%20Terminal", "image_url": "https://api.steamapis.com/image/item/730/Sealed%20Dead%20Hand%20Terminal"},
]

STEAM_PRICE_URL = "https://steamcommunity.com/market/priceoverview/?appid=730&currency=2&market_hash_name={hash}"
BAN_API_URL = "https://api.steampowered.com/ISteamUser/GetPlayerBans/v1/?key={key}&steamids={sid}"

IMAGE_SIZE = (54, 40)

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

# --- HELPERS ---
def resource_path(relative_path):
    try: base_path = sys._MEIPASS
    except Exception: base_path = os.path.abspath(".")
    return os.path.join(base_path, relative_path)

def fetch_price(hash_name: str) -> dict:
    url = STEAM_PRICE_URL.format(hash=hash_name)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            return json.loads(resp.read().decode())
    except Exception as e:
        return {"success": False, "error": str(e)}

def fetch_image(image_url: str):
    try:
        req = urllib.request.Request(image_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = resp.read()
        img = Image.open(io.BytesIO(data)).convert("RGBA")
        img.thumbnail(IMAGE_SIZE, Image.LANCZOS)
        return img
    except Exception: return None

def parse_gbp(price_str: str) -> float:
    try: return float(price_str.replace("£", "").replace(",", "").strip())
    except Exception: return 0.0

class SteamLauncher(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Steam Multi-Loader")
        self.geometry("500x800")

        self.accounts = self.load_accounts()
        self.secrets = self.scan_mafiles()
        self.init_ignore_file()

        # Ban and Inventory state
        self.inventory_visible = False
        self.inventory_panel = None
        self.case_prices = {}
        self.case_qty = {}
        self.price_str_vars = {}
        self.total_var = ctk.StringVar(value="£0.00")
        self._fetching = False
        self._ban_status_cache = {} # nick -> "clean" / "banned" / "loading"

        self._case_images = {}
        self._img_labels = {}

        self._load_inventory()
        self.setup_ui()
        
        # Start ban checking thread
        threading.Thread(target=self._check_all_bans, daemon=True).start()

    # --- Ban Check Feature ---
    def _check_all_bans(self):
        if not STEAM_API_KEY or STEAM_API_KEY == "YOUR_STEAM_API_KEY_HERE":
            self.update_status("Ban Check: API Key Missing", "#e05555")
            return

        for nick, info in self.accounts.items():
            sid = info.get("steamid", "").strip()
            if not sid: continue
            
            self._ban_status_cache[nick] = "loading"
            url = BAN_API_URL.format(key=STEAM_API_KEY, sid=sid)
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=5) as resp:
                    data = json.loads(resp.read().decode())
                    player = data["players"][0]
                    # Logic: Any VAC or Game ban marks as "banned"
                    is_banned = player.get("VACBanned") or player.get("NumberOfGameBans", 0) > 0
                    self._ban_status_cache[nick] = "banned" if is_banned else "clean"
                    # Refresh the row dot on the main thread
                    self.after(0, self.refresh_ui)
            except:
                self._ban_status_cache[nick] = "loading"
            time.sleep(0.2) # Small delay to avoid API spam

    # --- Persistence ---
    def _load_inventory(self):
        if os.path.exists(INVENTORY_FILE):
            try:
                with open(INVENTORY_FILE, "r") as f: saved = json.load(f)
            except Exception: saved = {}
        else: saved = {}
        for case in CASES:
            n = case["name"]
            self.case_qty[n] = ctk.IntVar(value=saved.get(n, 0))
            self.price_str_vars[n] = ctk.StringVar(value="£ —")

    def _save_inventory(self):
        data = {case["name"]: self.case_qty[case["name"]].get() for case in CASES}
        try:
            with open(INVENTORY_FILE, "w") as f: json.dump(data, f, indent=4)
        except Exception: pass

    def init_ignore_file(self):
        if not os.path.exists(IGNORE_FILE):
            with open(IGNORE_FILE, "w") as f:
                f.write("84105263\n235162502\nbackup.zip") # edit this to ignore folders

    def load_accounts(self):
        if os.path.exists(ACCOUNTS_FILE):
            with open(ACCOUNTS_FILE, "r") as f:
                try: return json.load(f)
                except: return {}
        return {}

    def save_accounts(self):
        with open(ACCOUNTS_FILE, "w") as f:
            json.dump(self.accounts, f, indent=4)

    def scan_mafiles(self):
        mapping = {}
        os.makedirs(MAFILES_DIR, exist_ok=True)
        for filename in os.listdir(MAFILES_DIR):
            if filename.lower().endswith(".mafile"):
                try:
                    with open(os.path.join(MAFILES_DIR, filename), "r") as f:
                        data = json.load(f)
                        user = data.get("account_name", "").lower()
                        secret = data.get("shared_secret", "")
                        if user and secret: mapping[user] = secret
                except: continue
        return mapping

    def clean_steam_data(self):
        if not messagebox.askyesno("Clean Data", "This will close Steam and wipe temporary userdata/login info. Continue?"):
            return
        try:
            self.update_status("Closing Steam...", "#ff4d4d")
            os.system("taskkill /f /im steam.exe /t >nul 2>&1")
            time.sleep(2)
            if os.path.exists(STEAM_USERDATA):
                with open(IGNORE_FILE, "r") as f:
                    ignore_list = [line.strip() for line in f if line.strip()]
                for item in os.listdir(STEAM_USERDATA):
                    item_path = os.path.join(STEAM_USERDATA, item)
                    if item in ignore_list: continue
                    try:
                        if os.path.isdir(item_path): shutil.rmtree(item_path)
                        else: os.remove(item_path)
                    except Exception as e: print(f"Could not delete {item}: {e}")
            if os.path.exists(STEAM_CONFIG_VDF):
                with open(STEAM_CONFIG_VDF, "w") as f: f.write("")
            self.update_status("Clean Complete!", "#1e7e55")
            messagebox.showinfo("Success", "Userdata cleaned and login history wiped.")
        except Exception as e:
            messagebox.showerror("Error", f"Cleanup failed: {e}")

    def update_status(self, text, color="#abb1bb"):
        self.status_label.configure(text=text, text_color=color)
        self.update()

    def reset_steam_registry(self):
        try:
            reg_key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", 0, winreg.KEY_ALL_ACCESS)
            winreg.SetValueEx(reg_key, "AutoLoginUser", 0, winreg.REG_SZ, "")
            winreg.SetValueEx(reg_key, "RememberPassword", 0, winreg.REG_DWORD, 0)
            winreg.CloseKey(reg_key)
        except: pass

    def delete_account(self, account_key):
        if messagebox.askyesno("Confirm", f"Remove '{account_key}'?"):
            if account_key in self.accounts:
                del self.accounts[account_key]
                self.save_accounts()
                self.refresh_ui()

    def open_add_account_window(self):
        dialog = ctk.CTkToplevel(self)
        dialog.title("Add Account")
        dialog.geometry("350x450")
        dialog.attributes("-topmost", True)
        ctk.CTkLabel(dialog, text="Add New Account", font=("Roboto", 18, "bold")).pack(pady=20)
        nick_entry = ctk.CTkEntry(dialog, placeholder_text="Nickname", width=250)
        nick_entry.pack(pady=10)
        user_entry = ctk.CTkEntry(dialog, placeholder_text="Username", width=250)
        user_entry.pack(pady=10)
        pass_entry = ctk.CTkEntry(dialog, placeholder_text="Password", width=250, show="*")
        pass_entry.pack(pady=10)
        sid_entry = ctk.CTkEntry(dialog, placeholder_text="SteamID64", width=250)
        sid_entry.pack(pady=10)

        def save_and_close():
            nick, user, pwd, sid = nick_entry.get().strip(), user_entry.get().strip(), pass_entry.get().strip(), sid_entry.get().strip()
            if nick and user and pwd:
                self.accounts[nick] = {"user": user, "pass": pwd, "steamid": sid}
                self.save_accounts()
                dialog.destroy()
                self.refresh_ui()
                threading.Thread(target=self._check_all_bans, daemon=True).start()

        ctk.CTkButton(dialog, text="Save", command=save_and_close).pack(pady=20)

    def refresh_ui(self):
        for widget in self.scroll_container.winfo_children(): widget.destroy()
        self.secrets = self.scan_mafiles()
        for acc_name in self.accounts.keys():
            user_val = self.accounts[acc_name]["user"].lower()
            has_ma = user_val in self.secrets
            
            row = ctk.CTkFrame(self.scroll_container, fg_color="transparent")
            row.pack(pady=4, padx=5, fill="x")

            # Ban Indicator Dot
            ban_status = self._ban_status_cache.get(acc_name, "none")
            dot_color = "#555555" # Default gray
            if ban_status == "clean": dot_color = "#2ecc71" # Green
            elif ban_status == "banned": dot_color = "#e74c3c" # Red
            
            ctk.CTkLabel(row, text="●", text_color=dot_color, font=("Roboto", 14)).pack(side="left", padx=5)

            btn_color = "#1e7e55" if has_ma else "#1f6aa5"
            btn = ctk.CTkButton(row, text=f"{acc_name} {'[2FA]' if has_ma else ''}",
                                command=lambda k=acc_name: self.launch_account(k),
                                fg_color=btn_color, height=40, anchor="w")
            btn.pack(side="left", fill="x", expand=True, padx=(0, 5))
            
            ctk.CTkButton(row, text="X", width=35, height=40, fg_color="#442222", hover_color="#aa3333",
                          command=lambda k=acc_name: self.delete_account(k)).pack(side="right")
        self.footer.configure(text=f"Active maFiles: {len(self.secrets)}")

    def launch_account(self, account_key):
        acc = self.accounts[account_key]
        username, password = acc["user"], acc["pass"]
        try:
            self.update_status("Cleaning Steam...", "#ff4d4d")
            os.system("taskkill /f /im steam.exe /t >nul 2>&1")
            os.system("taskkill /f /im steamwebhelper.exe /t >nul 2>&1")
            time.sleep(3)
            self.reset_steam_registry()
            subprocess.Popen([STEAM_PATH, "-login", "-noreactlogin"])
            time.sleep(8)
            pyautogui.hotkey("ctrl", "a"); pyautogui.press("backspace"); pyautogui.write(username)
            pyautogui.press("tab")
            pyautogui.hotkey("ctrl", "a"); pyautogui.press("backspace"); pyautogui.write(password)
            pyautogui.press("enter")
            if username.lower() in self.secrets:
                code = steam_totp.generate_twofactor_code_for_time(self.secrets[username.lower()], int(time.time()))
                time.sleep(8)
                try:
                    location = pyautogui.locateOnScreen(resource_path("find_code.png"), confidence=0.7)
                    if location: pyautogui.click(pyautogui.center(location))
                    else:
                        w, h = pyautogui.size()
                        pyautogui.click(w // 2, (h // 2) + 80)
                except: pass
                time.sleep(2); pyautogui.write(code); pyautogui.press("enter")
            self.update_status("Success!", "#1e7e55")
        except Exception as e: messagebox.showerror("Error", str(e))

    def setup_ui(self):
        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.pack(pady=(10, 5), padx=20)
        ctk.CTkButton(btn_row, text="+ Add Account", command=self.open_add_account_window, width=130).pack(side="left", padx=4)
        ctk.CTkButton(btn_row, text="🧹 Clean Data", command=self.clean_steam_data, fg_color="#6b3e23", width=130).pack(side="left", padx=4)
        ctk.CTkButton(btn_row, text="🎒 Inventory", command=self.toggle_inventory, fg_color="#7a5c1e", width=110).pack(side="left", padx=4)
        ctk.CTkButton(self, text="Launch Steam (No Login)", command=lambda: subprocess.Popen([STEAM_PATH]), fg_color="#333333", width=390).pack(pady=(5, 10))
        self.scroll_container = ctk.CTkScrollableFrame(self, width=450, height=420)
        self.scroll_container.pack(pady=5, padx=20, fill="both", expand=True)
        self.status_label = ctk.CTkLabel(self, text="Ready", font=("Roboto", 13, "italic"), height=30)
        self.status_label.pack(pady=(5, 0))
        self.footer = ctk.CTkLabel(self, text="Scanning...", text_color="#666666", font=("Roboto", 11))
        self.footer.pack(pady=(0, 10))
        self.refresh_ui()

    # --- Inventory Panel logic (No changes to existing logic) ---
    def toggle_inventory(self):
        if self.inventory_visible: self._hide_inventory()
        else: self._show_inventory()

    def _show_inventory(self):
        self.inventory_visible = True
        self.inv_btn_text = "✕ Close Inventory"
        mx, my, mw, mh = self.winfo_x(), self.winfo_y(), self.winfo_width(), self.winfo_height()
        panel = ctk.CTkToplevel(self)
        panel.title(""); panel.geometry(f"380x{mh}+{mx + mw + 6}+{my}"); panel.resizable(False, False)
        panel.protocol("WM_DELETE_WINDOW", self._hide_inventory); panel.transient(self)
        self.inventory_panel = panel
        self._img_labels = {}
        self._build_inventory_panel(panel)
        threading.Thread(target=self._fetch_all, daemon=True).start()

    def _hide_inventory(self):
        self.inventory_visible = False
        if self.inventory_panel and self.inventory_panel.winfo_exists(): self.inventory_panel.destroy()
        self.inventory_panel = None
        self._save_inventory()

    def _build_inventory_panel(self, panel):
        header = ctk.CTkFrame(panel, fg_color="#1a1a2e", corner_radius=0); header.pack(fill="x")
        ctk.CTkLabel(header, text="🎒  CASE INVENTORY", font=("Roboto", 15, "bold"), text_color="#e8a020").pack(pady=12)
        self.fetch_btn = ctk.CTkButton(panel, text="⟳  Refresh Prices", command=self._manual_refresh, fg_color="#1f3a5f", height=32, width=200)
        self.fetch_btn.pack(pady=(8, 4))
        self.price_status = ctk.CTkLabel(panel, text="Loading images & prices…", font=("Roboto", 11), text_color="#888888"); self.price_status.pack(pady=(0, 6))
        scroll = ctk.CTkScrollableFrame(panel, width=350, height=360); scroll.pack(padx=10, pady=8, fill="both", expand=True)
        self._dot_labels, self._subtotal_vars = {}, {}
        for case in CASES: self._build_case_row(scroll, case)
        total_frame = ctk.CTkFrame(panel, fg_color="#161622", corner_radius=0); total_frame.pack(fill="x")
        ctk.CTkLabel(total_frame, text="TOTAL VALUE", font=("Roboto", 11), text_color="#888888").pack(pady=(12, 0))
        ctk.CTkLabel(total_frame, textvariable=self.total_var, font=("Roboto", 26, "bold"), text_color="#e8a020").pack()
        ctk.CTkLabel(total_frame, text="based on lowest Steam GBP prices", font=("Roboto", 10), text_color="#555555").pack(pady=(0, 12))

    def _build_case_row(self, parent, case):
        name = case["name"]
        row = ctk.CTkFrame(parent, fg_color="#1e1e2e", corner_radius=8); row.pack(fill="x", pady=4, padx=2)
        img_label = ctk.CTkLabel(row, text="⬜", width=IMAGE_SIZE[0], height=IMAGE_SIZE[1], font=("Roboto", 8), text_color="#333333")
        img_label.pack(side="left", padx=(8, 6), pady=8); self._img_labels[name] = img_label
        if name in self._case_images: img_label.configure(image=self._case_images[name], text="")
        info = ctk.CTkFrame(row, fg_color="transparent"); info.pack(side="left", fill="both", expand=True, padx=(0, 8), pady=6)
        top = ctk.CTkFrame(info, fg_color="transparent"); top.pack(fill="x")
        dot = ctk.CTkLabel(top, text="●", font=("Roboto", 10), text_color="#555555", width=12); dot.pack(side="left"); self._dot_labels[name] = dot
        ctk.CTkLabel(top, text=name, font=("Roboto", 11, "bold"), text_color="#cccccc", anchor="w").pack(side="left", padx=(4, 0), fill="x", expand=True)
        ctk.CTkLabel(top, textvariable=self.price_str_vars[name], font=("Roboto", 11, "bold"), text_color="#4caf80", width=58, anchor="e").pack(side="right")
        bot = ctk.CTkFrame(info, fg_color="transparent"); bot.pack(fill="x", pady=(4, 0))
        ctk.CTkLabel(bot, text="Qty:", font=("Roboto", 11), text_color="#888888").pack(side="left")
        ctk.CTkButton(bot, text="−", width=28, height=26, fg_color="#2a2a3e", command=lambda n=name: self._adj_qty(n, -1)).pack(side="left", padx=(5, 2))
        qty_entry = ctk.CTkEntry(bot, textvariable=self.case_qty[name], width=46, height=26, justify="center")
        qty_entry.pack(side="left", padx=2); qty_entry.bind("<KeyRelease>", lambda *_: self._recalc())
        ctk.CTkButton(bot, text="+", width=28, height=26, fg_color="#2a2a3e", command=lambda n=name: self._adj_qty(n, 1)).pack(side="left", padx=(2, 0))
        sub_var = ctk.StringVar(value="= £0.00"); self._subtotal_vars[name] = sub_var
        ctk.CTkLabel(bot, textvariable=sub_var, font=("Roboto", 10), text_color="#7a8299", anchor="e").pack(side="right")

    def _load_images_thread(self):
        for case in CASES:
            name, pil_img = case["name"], fetch_image(case["image_url"])
            if pil_img:
                ctk_img = ctk.CTkImage(light_image=pil_img, dark_image=pil_img, size=IMAGE_SIZE)
                self._case_images[name] = ctk_img
                lbl = self._img_labels.get(name)
                if lbl and lbl.winfo_exists(): lbl.after(0, lambda l=lbl, i=ctk_img: l.configure(image=i, text=""))

    def _fetch_all(self):
        if self._fetching: return
        self._fetching = True
        self.fetch_btn.configure(state="disabled", text="Fetching…")
        threading.Thread(target=self._load_images_thread, daemon=True).start()
        for case in CASES:
            name = case["name"]; self._dot_labels[name].configure(text_color="#e8a020")
            data = fetch_price(case["hash"])
            if data.get("success"):
                low = data.get("lowest_price", "—")
                self.case_prices[name] = parse_gbp(low)
                self.price_str_vars[name].set(low)
                self._dot_labels[name].configure(text_color="#4caf80")
            else:
                self.price_str_vars[name].set("ERR"); self._dot_labels[name].configure(text_color="#e05555")
            self._recalc(); time.sleep(1.2)
        self.price_status.configure(text=f"Updated: {time.strftime('%H:%M:%S')}")
        self.fetch_btn.configure(state="normal", text="⟳  Refresh Prices")
        self._fetching = False

    def _manual_refresh(self): threading.Thread(target=self._fetch_all, daemon=True).start()
    def _adj_qty(self, name, delta): self.case_qty[name].set(max(0, self.case_qty[name].get() + delta)); self._recalc(); self._save_inventory()
    def _recalc(self):
        total = 0.0
        for case in CASES:
            n = case["name"]; sub = self.case_qty[n].get() * self.case_prices.get(n, 0.0); total += sub
            if n in self._subtotal_vars: self._subtotal_vars[n].set(f"= £{sub:.2f}")
        self.total_var.set(f"£{total:,.2f}")

if __name__ == "__main__":
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    app = SteamLauncher()
    app.mainloop()