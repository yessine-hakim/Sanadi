"""Standalone image predictors from the Sanadi v11 export (DR, thermal foot, DFU, tongue, cataract).

The tabular diabetes model and the late-fusion tier are retired: the ADA glycemic
category is decided in Django (`monitoring/glycemic.py`) and the tier is derived in
`monitoring/services/tier.py`. Nothing in the app imports this module.
"""
import cv2
import numpy as np
import torch
import torch.nn as nn
import timm
from PIL import Image
from torchvision import transforms, models
import segmentation_models_pytorch as smp
from torch.cuda.amp import autocast


# === MODELE 2 : DR V5.1 BINARY ===
# Sources :
#   - Notebook training : Binary_DR_Phase1_v5_1_COLAB (1).ipynb
#   - Internal AUC = 0.9827 | F1 = 0.9478 | DR-Recall = 0.934
#   - External AUC : IDRiD = 0.9907 | APTOS = 0.9963
#   - Architecture : EfficientNetV2-S, Focal Loss, circular masking, 512x512
#   - Threshold Youden = 0.511 (Sens=0.924, Spec=0.965)
#
# Note v11 : self.threshold est le seuil Youden optimal pour la decision binaire.
# Pour la fusion, on retourne la probabilite continue (probs[1]). Le threshold
# est utilise uniquement par la cascade (cellule 21) pour decider d'appeler V8.
class DRBinaryPredictor:
    def __init__(self, model_path, device='cuda'):
        self.device = device
        self.model = timm.create_model(
            'tf_efficientnetv2_s.in21k_ft_in1k', pretrained=False, num_classes=2,
            drop_rate=0.4, drop_path_rate=0.3,
        )
        ckpt = torch.load(model_path, map_location=device, weights_only=False)
        if 'model_state_dict' in ckpt:
            self.model.load_state_dict(ckpt['model_state_dict'])
        else:
            self.model.load_state_dict(ckpt)
        self.model.to(device).eval()
        self.transform = transforms.Compose([
            transforms.Resize((512, 512)), transforms.ToTensor(),
            transforms.Normalize([0.485,0.456,0.406], [0.229,0.224,0.225]),
        ])
        self.threshold = 0.511  # Youden's J optimal (Sens=0.924, Spec=0.965)
        print(f" DR V5.1 binary — threshold Youden = {self.threshold}")

    def predict(self, image_path):
        """Retourne P(DR) continue. Le seuillage binaire (vs threshold)
        est laisse aux callers (ex: cascade -> V8)."""
        img = Image.open(image_path).convert('RGB')
        x = self.transform(img).unsqueeze(0).to(self.device)
        with torch.no_grad():
            probs = torch.softmax(self.model(x), dim=1)[0].cpu().numpy()
        return float(probs[1])


# === MODELE 3 : DR V8 SEVERITY ===
class CFG_V8:
    model_name='convnext_base.fb_in22k_ft_in1k_384'
    num_classes=4; img_size=728; in_chans=4; drop_rate=0.3; drop_path=0.3

def preprocess_image_v8(path, size=CFG_V8.img_size):
    img = cv2.imread(str(path))
    if img is None: return np.zeros((size, size, 3), dtype=np.uint8)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (5,5), 0)
    _, th = cv2.threshold(blur, 15, 255, cv2.THRESH_BINARY)
    cnts, _ = cv2.findContours(th, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if cnts:
        c = max(cnts, key=cv2.contourArea)
        (cx,cy), r = cv2.minEnclosingCircle(c)
        cx, cy, r = int(cx), int(cy), int(r)
        mask = np.zeros(gray.shape, dtype=np.uint8)
        cv2.circle(mask, (cx,cy), int(r*0.97), 255, -1)
        img = cv2.bitwise_and(img, img, mask=mask)
        x1, y1 = max(0,cx-r), max(0,cy-r)
        x2, y2 = min(img.shape[1],cx+r), min(img.shape[0],cy+r)
        img = img[y1:y2, x1:x2]
    h, w = img.shape[:2]
    if h == 0 or w == 0: return np.zeros((size, size, 3), dtype=np.uint8)
    s = size/max(h,w); nh,nw = int(h*s), int(w*s)
    img = cv2.resize(img, (nw,nh), interpolation=cv2.INTER_AREA)
    ph, pw = size-nh, size-nw; t,l = ph//2, pw//2
    img = cv2.copyMakeBorder(img, t,ph-t, l,pw-l, cv2.BORDER_CONSTANT, value=[0,0,0])
    return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)

def extract_green_enhanced_v8(img_rgb):
    g = img_rgb[:,:,1].astype(np.float32)
    b = cv2.GaussianBlur(g, (0,0), sigmaX=CFG_V8.img_size//30)
    e = cv2.addWeighted(g, 4.0, b, -4.0, 128.0)
    return np.clip(e, 0, 255).astype(np.uint8)

def norm4ch_v8(img, ge):
    M=[0.485,0.456,0.406]; S=[0.229,0.224,0.225]; GM,GS=0.500,0.250
    f = img.astype(np.float32)/255.0
    for c in range(3): f[:,:,c] = (f[:,:,c]-M[c])/S[c]
    gf = ge.astype(np.float32)/255.0; gf = (gf-GM)/GS
    return torch.from_numpy(np.dstack([f, gf])).permute(2,0,1).float()

class TriplePoolModel(nn.Module):
    def __init__(self, backbone, num_features=1024, num_classes=4):
        super().__init__()
        self.backbone = backbone
        self.avg_pool = nn.AdaptiveAvgPool2d(1)
        self.max_pool = nn.AdaptiveMaxPool2d(1)
        self.quad_pool = nn.AdaptiveAvgPool2d(2)
        total = num_features*6
        self.drop = nn.Dropout(CFG_V8.drop_rate)
        self.head = nn.Linear(total, num_classes)
    def forward(self, x):
        f = self.backbone.forward_features(x)
        avg = self.avg_pool(f).flatten(1)
        mx = self.max_pool(f).flatten(1)
        quad = self.quad_pool(f).flatten(1)
        return self.head(self.drop(torch.cat([avg,mx,quad], dim=1)))

def tta_pred_v8(model, t):
    tfs = [
        lambda x: x, lambda x: torch.flip(x,[3]), lambda x: torch.flip(x,[2]),
        lambda x: torch.flip(x,[2,3]), lambda x: torch.rot90(x,1,[2,3]),
        lambda x: torch.rot90(x,2,[2,3]), lambda x: torch.rot90(x,3,[2,3]),
        lambda x: torch.flip(torch.rot90(x,1,[2,3]), [3]),
    ]
    with torch.no_grad():
        with autocast():
            ps = [torch.softmax(model(f(t)), 1) for f in tfs]
    return torch.stack(ps).mean(0)

class DRSeverityPredictor:
    GRADE_NAMES = ['Mild','Moderate','Severe','Proliferative']
    def __init__(self, model_path, device='cuda'):
        self.device = device
        backbone = timm.create_model(CFG_V8.model_name, pretrained=False, num_classes=0,
            in_chans=CFG_V8.in_chans, drop_rate=0.0, drop_path_rate=CFG_V8.drop_path)
        self.model = TriplePoolModel(backbone, 1024, 4)
        ckpt = torch.load(model_path, map_location=device, weights_only=False)
        if isinstance(ckpt, dict) and 'model_state_dict' in ckpt:
            self.model.load_state_dict(ckpt['model_state_dict'])
        else:
            self.model.load_state_dict(ckpt)
        self.model.to(device).eval()
        print(" DR V8 severity — ConvNeXt + TriplePool + TTA")

    def predict(self, image_path):
        img = preprocess_image_v8(image_path)
        ge = extract_green_enhanced_v8(img)
        x = norm4ch_v8(img, ge).unsqueeze(0).to(self.device)
        probs = tta_pred_v8(self.model, x)[0].cpu().numpy()
        idx = int(probs.argmax())
        return {'grade': idx+1, 'grade_name': self.GRADE_NAMES[idx],
                'probs': probs, 'confidence': float(probs.max())}


# === MODELE 4 : THERMAL FOOT ===
class ThermalFootPredictor:
    def __init__(self, model_path, device='cuda'):
        self.device = device
        self.model = timm.create_model('resnet50', pretrained=False, num_classes=2)
        ckpt = torch.load(model_path, map_location=device, weights_only=False)
        if isinstance(ckpt, dict) and 'state_dict' in ckpt:
            self.model.load_state_dict(ckpt['state_dict'])
        else:
            self.model.load_state_dict(ckpt)
        self.model.to(device).eval()
        self.transform = transforms.Compose([
            transforms.Resize((224,224)), transforms.ToTensor(),
            transforms.Normalize([0.485,0.456,0.406], [0.229,0.224,0.225]),
        ])
        print(" ThermalFoot — ResNet50 224px")

    def predict(self, image_path):
        img = Image.open(image_path).convert('RGB')
        x = self.transform(img).unsqueeze(0).to(self.device)
        with torch.no_grad():
            probs = torch.softmax(self.model(x), dim=1)[0].cpu().numpy()
        return float(probs[0])  # P(DF)


# === MODELE 5 : DFU UNET ===
class DFUSegmentationPredictor:
    def __init__(self, model_path, device='cuda'):
        self.device = device
        self.model = smp.Unet(encoder_name="resnet34", encoder_weights=None,
                              in_channels=3, classes=1, activation=None)
        ckpt = torch.load(model_path, map_location=device, weights_only=False)
        if isinstance(ckpt, dict) and 'state_dict' in ckpt:
            self.model.load_state_dict(ckpt['state_dict'])
        else:
            self.model.load_state_dict(ckpt)
        self.model.to(device).eval()
        self.transform = transforms.Compose([
            transforms.Resize((512,512)), transforms.ToTensor(),
            transforms.Normalize([0.485,0.456,0.406], [0.229,0.224,0.225]),
        ])
        self.threshold = 0.5
        print(" DFU UNet — Dice 0.8706")

    def predict(self, image_path, use_tta=True):
        img = Image.open(image_path).convert('RGB')
        x = self.transform(img).unsqueeze(0).to(self.device)
        with torch.no_grad():
            if use_tta:
                l1 = self.model(x)
                l2 = torch.flip(self.model(torch.flip(x,[3])), [3])
                l3 = torch.flip(self.model(torch.flip(x,[2])), [2])
                logits = (l1+l2+l3)/3.0
            else:
                logits = self.model(x)
            probs_map = torch.sigmoid(logits)[0,0].cpu().numpy()
        mask = (probs_map >= self.threshold).astype(np.uint8)
        ratio = float(mask.sum()/mask.size)
        max_p = float(probs_map.max())
        if ratio >= 0.001:
            score = min(0.5 + ratio*20 + max_p*0.2, 1.0)
        elif max_p >= 0.5:
            score = 0.3 + max_p*0.3
        else:
            score = max_p*0.4
        return float(score)


# === MODELE 6 : TONGUE ===
class TonguePredictor:
    """Wrapper du Tongue ResNet50.

    Architecture confirmee par inspection du checkpoint :
    - Backbone : ResNet50 (torchvision)
    - Classifier : nn.Sequential(Dropout, Linear(2048, 1))
    - Output : 1 logit -> sigmoid -> P(diabete)
    - Binary classification avec BCE loss
    """

    def __init__(self, model_path, device='cuda'):
        self.device = device

        self.model = models.resnet50(weights=None)
        in_f = self.model.fc.in_features  # 2048

        self.model.fc = nn.Sequential(
            nn.Dropout(p=0.5),
            nn.Linear(in_f, 1),
        )

        ckpt = torch.load(model_path, map_location=device, weights_only=False)
        if isinstance(ckpt, dict):
            if 'state_dict' in ckpt:
                state_dict = ckpt['state_dict']
            elif 'model_state_dict' in ckpt:
                state_dict = ckpt['model_state_dict']
            else:
                state_dict = ckpt
        else:
            state_dict = ckpt

        try:
            self.model.load_state_dict(state_dict, strict=True)
            self.arch_used = 'resnet50_dropout_linear1'
            print("[OK] Tongue loaded — ResNet50 + Dropout + Linear(2048, 1)")
        except Exception as e:
            print(f"[WARN] Strict loading failed: {str(e)[:100]}")
            print("[INFO] Trying alternative architectures...")

            try:
                self.model = models.resnet50(weights=None)
                self.model.fc = nn.Sequential(
                    nn.Identity(),
                    nn.Linear(in_f, 1),
                )
                self.model.load_state_dict(state_dict, strict=True)
                self.arch_used = 'resnet50_identity_linear1'
                print(" Tongue loaded — Identity + Linear(2048, 1)")
            except Exception:
                try:
                    self.model = models.resnet50(weights=None)
                    self.model.fc = nn.Sequential(
                        nn.Flatten(),
                        nn.Linear(in_f, 1),
                    )
                    self.model.load_state_dict(state_dict, strict=True)
                    self.arch_used = 'resnet50_flatten_linear1'
                    print("[OK] Tongue loaded — Flatten + Linear(2048, 1)")
                except Exception:
                    print("[WARN] All strict attempts failed, using non-strict")
                    self.model = models.resnet50(weights=None)
                    self.model.fc = nn.Sequential(
                        nn.Dropout(p=0.5),
                        nn.Linear(in_f, 1),
                    )
                    msg = self.model.load_state_dict(state_dict, strict=False)
                    self.arch_used = 'resnet50_nonstrict'
                    print(f"  Missing : {len(msg.missing_keys)}")
                    print(f"  Unexpected : {len(msg.unexpected_keys)}")

        self.model.to(device).eval()

        self.transform = transforms.Compose([
            transforms.Resize((224, 224)),
            transforms.ToTensor(),
            transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
        ])

        print(f"     Architecture : {self.arch_used}")
        print("     Output       : 1 logit -> sigmoid -> P(diabete)")

    def predict(self, image_path):
        """Predict P(diabetes) from tongue image."""
        img = Image.open(image_path).convert('RGB')
        x = self.transform(img).unsqueeze(0).to(self.device)
        with torch.no_grad():
            logit = self.model(x)
            p_diabetes = torch.sigmoid(logit).squeeze().cpu().item()
        return float(p_diabetes)


# === MODELE 7 : CATARACT (MobileNetV3-Large, 4-class) ===
class CataractPredictor:
    """Wrapper du modele Cataract de Ghofrane.

    Architecture (verifiee par inspection du checkpoint et de build_model('mobilenet')) :
    - Backbone : MobileNetV3-Large (torchvision)
    - Classifier : Sequential(
          Linear(960, 256), Hardswish(),
          Dropout(0.3), Linear(256, 4)
      )
    - Output : 4 logits -> softmax -> [normale, legere, moderee, severe]

    On expose :
    - predict(path) -> dict avec :
        * grade        : int 0..3 (0=normale)
        * grade_name   : str
        * confidence   : float (max softmax)
        * probs        : list de 4 floats
        * p_cataract   : float = P(toute cataracte) = 1 - P(normale)
                         C'est cette valeur qui rentre dans la fusion.
    """

    CLASS_NAMES = ['normale', 'legere', 'moderee', 'severe']
    IMG_SIZE    = 224
    MEAN        = [0.485, 0.456, 0.406]
    STD         = [0.229, 0.224, 0.225]

    def __init__(self, model_path, device='cuda'):
        self.device = device

        # Architecture exacte issue du build_model('mobilenet') de Ghofrane
        self.model = models.mobilenet_v3_large(weights=None)
        n = self.model.classifier[0].in_features  # 960

        self.model.classifier = nn.Sequential(
            nn.Linear(n, 256),
            nn.Hardswish(),
            nn.Dropout(0.3),
            nn.Linear(256, 4),
        )

        # Charger le checkpoint (Ghofrane sauvegarde un dict)
        ckpt = torch.load(model_path, map_location=device, weights_only=False)
        if isinstance(ckpt, dict):
            if 'model_state_dict' in ckpt:
                state_dict = ckpt['model_state_dict']
            elif 'state_dict' in ckpt:
                state_dict = ckpt['state_dict']
            else:
                state_dict = ckpt
        else:
            state_dict = ckpt

        try:
            self.model.load_state_dict(state_dict, strict=True)
            self.arch_used = 'mobilenetv3_large_strict'
            print("[OK] Cataract loaded — MobileNetV3-Large (strict)")
        except Exception as e:
            print(f"[WARN] Strict loading failed: {str(e)[:120]}")
            print("[INFO] Retrying with strict=False")
            msg = self.model.load_state_dict(state_dict, strict=False)
            self.arch_used = 'mobilenetv3_large_nonstrict'
            print(f"  Missing keys    : {len(msg.missing_keys)}")
            print(f"  Unexpected keys : {len(msg.unexpected_keys)}")

        self.model.to(device).eval()

        self.transform = transforms.Compose([
            transforms.Resize((self.IMG_SIZE, self.IMG_SIZE)),
            transforms.ToTensor(),
            transforms.Normalize(self.MEAN, self.STD),
        ])

        # Afficher les metadonnees du checkpoint si presentes
        if isinstance(ckpt, dict):
            for key in ['test_accuracy', 'test_f1_macro', 'test_auc_macro']:
                if key in ckpt:
                    print(f"     {key:18s} : {ckpt[key]}")

        print(f"     Architecture : {self.arch_used}")
        print(f"     Classes      : {self.CLASS_NAMES}")

    def predict(self, image_path):
        """Predict cataract grade.

        Returns:
            dict {grade, grade_name, confidence, probs, p_cataract}
        """
        img = Image.open(image_path).convert('RGB')
        x = self.transform(img).unsqueeze(0).to(self.device)
        with torch.no_grad():
            probs = torch.softmax(self.model(x), dim=1)[0].cpu().numpy()

        grade = int(probs.argmax())
        return {
            'grade'      : grade,
            'grade_name' : self.CLASS_NAMES[grade],
            'confidence' : float(probs[grade]),
            'probs'      : probs.tolist(),
            # P(toute cataracte) = somme des classes >= 1
            'p_cataract' : float(probs[1] + probs[2] + probs[3]),
        }
