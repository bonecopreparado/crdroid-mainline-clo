// SPDX-License-Identifier: Apache-2.0
// Quem é avisado quando a conexão e o hotspot trocam a mesma interface. O run.sh põe aqui
// dentro os métodos do WifiNative.java que decidem isso.
import java.util.*;

class Log {
    static final List<String> alarms = new ArrayList<>();

    static void d(String tag, String text) {}
    static void i(String tag, String text) {}
    static void wtf(String tag, String text) { alarms.add(text); }
}

class TextUtils {
    static boolean equals(String a, String b) { return Objects.equals(a, b); }
}

class ArraySet<T> extends HashSet<T> {}

class DeviceWiphyCapabilities {}

class WifiHal {
    static class WifiInterface {}
}

class VendorHal {
    boolean ready, supported;

    boolean isVendorHalReady() { return ready; }
    boolean isVendorHalSupported() { return supported; }
}

class Properties {
    String getString(String name, String fallback) { return fallback; }
}

public class IfaceTest {
    interface InterfaceCallback {
        void onDestroyed(String name);
    }

    static class NetworkObserverInternal {}

    static final String TAG = "teste";
    static int failures;
    final Object mLock = new Object();
    final IfaceManager mIfaceMgr = new IfaceManager();
    final VendorHal mWifiVendorHal = new VendorHal();
    final Properties mPropertyService = new Properties();
    final List<String> told = new ArrayList<>();

    void onClientInterfaceForConnectivityDestroyed(Iface iface) {}
    void onClientInterfaceForScanDestroyed(Iface iface) {}
    void onSoftApInterfaceDestroyed(Iface iface) {}

    /* MÉTODOS */

    Iface up(int type, String owner) {
        Iface iface = mIfaceMgr.allocateIface(type);
        iface.externalListener = name -> told.add(owner + " perdeu " + name);
        iface.name = handleIfaceCreationWhenVendorHalNotSupported(iface);
        return iface;
    }

    static void check(String what, Object got, Object want) {
        boolean ok = Objects.equals(got, want);
        failures += ok ? 0 : 1;
        System.out.println((ok ? "OK    " : "FALHA ") + what + (ok ? "" : ": " + got + ", esperado " + want));
    }

    public static void main(String[] args) {
        IfaceTest t = new IfaceTest();
        t.up(Iface.IFACE_TYPE_STA_FOR_CONNECTIVITY, "wifi");
        t.up(Iface.IFACE_TYPE_AP, "hotspot");
        check("o hotspot toma a interface e o Wi-Fi fica sabendo", t.told, List.of("wifi perdeu wlan0"));
        t.told.clear();
        t.up(Iface.IFACE_TYPE_STA_FOR_CONNECTIVITY, "wifi");
        check("o Wi-Fi volta e o hotspot fica sabendo", t.told, List.of("hotspot perdeu wlan0"));

        t = new IfaceTest();
        t.up(Iface.IFACE_TYPE_STA_FOR_CONNECTIVITY, "wifi");
        t.mIfaceMgr.allocateIface(Iface.IFACE_TYPE_P2P).name = "p2p-dev-wlan0";
        t.up(Iface.IFACE_TYPE_AP, "hotspot");
        check("com o Wi-Fi Direct ligado, a conexão perde a interface", t.told, List.of("wifi perdeu wlan0"));
        check("o Wi-Fi Direct continua com a dele", t.mIfaceMgr.hasAnyP2pIface(), true);
        check("e nada vira alarme no log", Log.alarms, List.of());

        t = new IfaceTest();
        t.mWifiVendorHal.supported = true;
        Iface iface = t.up(Iface.IFACE_TYPE_STA_FOR_CONNECTIVITY, "wifi");
        t.onInterfaceDestroyed(iface);
        check("um HAL que existe e caiu ainda deixa a recuperação avisar", t.told, List.of());
        t.mWifiVendorHal.ready = true;
        t.onInterfaceDestroyed(iface);
        check("com um HAL pronto, nada muda", t.told, List.of("wifi perdeu wlan0"));

        System.out.println(failures + " falha(s)");
        System.exit(failures == 0 ? 0 : 1);
    }
}
