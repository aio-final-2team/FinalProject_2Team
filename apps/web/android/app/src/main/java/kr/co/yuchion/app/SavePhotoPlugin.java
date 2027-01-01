package kr.co.yuchion.app;

import android.Manifest;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.provider.MediaStore;
import android.util.Base64;
import com.getcapacitor.PermissionState;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import com.getcapacitor.annotation.Permission;
import com.getcapacitor.annotation.PermissionCallback;
import java.io.File;
import java.io.IOException;
import java.io.OutputStream;

/** 크게 보던 사진을 폰 사진첩의 '유치온' 앨범에 넣는다. 안드로이드 10부터는 허용을 묻지 않는다 */
@CapacitorPlugin(name = "SavePhoto", permissions = @Permission(alias = "photos", strings = Manifest.permission.WRITE_EXTERNAL_STORAGE))
public class SavePhotoPlugin extends Plugin {
    private static final String ALBUM = "유치온";

    @PluginMethod
    public void save(PluginCall call) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q && getPermissionState("photos") != PermissionState.GRANTED) {
            requestPermissionForAlias("photos", call, "asked");
            return;
        }
        write(call);
    }

    @PermissionCallback
    private void asked(PluginCall call) {
        if (getPermissionState("photos") == PermissionState.GRANTED) write(call);
        else call.reject("사진을 저장하도록 허용하지 않았어요");
    }

    private void write(PluginCall call) {
        String data = call.getString("data");
        String name = call.getString("name");
        if (data == null || data.isEmpty() || name == null) {
            call.reject("저장할 사진이 없어요");
            return;
        }
        ContentResolver photos = getContext().getContentResolver();
        Uri saved = null;
        try {
            byte[] bytes = Base64.decode(data, Base64.DEFAULT);
            ContentValues row = new ContentValues();
            row.put(MediaStore.Images.Media.DISPLAY_NAME, name);
            row.put(MediaStore.Images.Media.MIME_TYPE, call.getString("mime", "image/jpeg"));
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                row.put(MediaStore.Images.Media.RELATIVE_PATH, Environment.DIRECTORY_PICTURES + "/" + ALBUM);
                row.put(MediaStore.Images.Media.IS_PENDING, 1); // 다 쓰기 전에는 사진첩에 보이지 않는다
            } else {
                File album = new File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_PICTURES), ALBUM);
                if (!album.isDirectory() && !album.mkdirs()) throw new IOException("앨범을 만들지 못했어요");
                File file = new File(album, name);
                if (file.exists()) file = new File(album, System.currentTimeMillis() + "_" + name); // 10부터는 폰이 이름을 비켜 준다
                row.put(MediaStore.Images.Media.DATA, file.getAbsolutePath());
            }
            saved = photos.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, row);
            if (saved == null) throw new IOException("사진첩을 열지 못했어요");
            try (OutputStream out = photos.openOutputStream(saved)) {
                if (out == null) throw new IOException("사진첩에 쓰지 못했어요");
                out.write(bytes);
            }
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                ContentValues done = new ContentValues();
                done.put(MediaStore.Images.Media.IS_PENDING, 0);
                photos.update(saved, done, null, null);
            }
            call.resolve();
        } catch (IOException | RuntimeException e) {
            if (saved != null) photos.delete(saved, null, null); // 쓰다 만 사진을 남기지 않는다
            call.reject("사진을 저장하지 못했어요", e);
        }
    }
}
