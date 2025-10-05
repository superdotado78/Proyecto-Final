from flask import Flask, render_template, request, redirect, url_for, session, flash
import pymysql
from werkzeug.security import check_password_hash, generate_password_hash
from config import DB_CONFIG

app = Flask(__name__)
app.secret_key = 'clave_secreta_ferremas'

# --- Conexión a DB ---
def get_db_connection():
    return pymysql.connect(
        host=DB_CONFIG['host'],
        user=DB_CONFIG['user'],
        password=DB_CONFIG['password'],
        db=DB_CONFIG['db'],
        port=DB_CONFIG['port']
    )

# --- Funciones de Carrito ---
def init_cart():
    if 'carrito' not in session:
        session['carrito'] = {}

def get_cart_total():
    """ Calcula el total del carrito, asegurando que la cantidad sea un entero """
    total = sum(item['precio'] * int(item['cantidad']) for item in session.get('carrito', {}).values())
    return round(total, 2)

# --- Rutas de Navegación y Sesión ---

@app.route('/')
def home():
    return redirect(url_for('tienda'))

@app.route('/tienda')
def tienda():
    init_cart()
    conn = get_db_connection()
    cursor = conn.cursor()
    # CAMBIO CRUCIAL: Añadir 'imagen_url' y 'activo = 1'
    cursor.execute("SELECT id, nombre, cantidad, precio, imagen_url FROM productos WHERE cantidad > 0 AND activo = 1 ORDER BY nombre")
    productos = cursor.fetchall()
    conn.close()
    return render_template('tienda.html', productos=productos)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        usuario = request.form['usuario']
        password = request.form['password']

        conn = get_db_connection()
        cursor = conn.cursor()
        
        # PASO A: La consulta DEBE OBTENER 'activo' (será user_data[3])
        cursor.execute("SELECT idusuario, password, rol, activo FROM usuarios WHERE usuario = %s", (usuario,))
        user_data = cursor.fetchone()
        conn.close()

        # PASO B: Verificar 3 cosas: 1. Existe, 2. Contraseña es correcta, 3. ESTÁ ACTIVO (user_data[3] == 1)
        if user_data and check_password_hash(user_data[1], password) and user_data[3] == 1:
            
            # Si pasa las 3 verificaciones, inicia sesión
            session['usuario_id'] = user_data[0]
            session['usuario'] = usuario
            session['rol'] = user_data[2]
            
            flash("¡Bienvenido!", "success")
            return redirect(url_for('dashboard'))
        else:
            # Mensaje genérico, sin revelar si falló el usuario/password o el estado 'activo'
            flash("Credenciales inválidas o la cuenta está inactiva.", "error")
    
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.pop('usuario', None)
    session.pop('usuario_id', None)
    session.pop('rol', None)
    session.pop('carrito', None) 
    flash("Has cerrado sesión.", "success")
    return redirect(url_for('login'))

@app.route('/dashboard')
def dashboard():
    if 'usuario' not in session:
        flash("Debes iniciar sesión para acceder al Dashboard.", "error")
        return redirect(url_for('login'))
    
    return render_template('dashboard.html', 
                           usuario=session['usuario'], 
                           rol=session['rol'])


# --- RUTAS DE CARRITO ---

@app.route('/carrito')
def ver_carrito():
    init_cart()
    total = get_cart_total()
    return render_template('carrito.html', carrito=session['carrito'], total=total)

@app.route('/agregar_carrito/<int:id>', methods=['POST'])
def agregar_carrito(id):
    init_cart()
    
    try:
        cantidad = int(request.form.get('cantidad', 1))
        if cantidad <= 0:
            raise ValueError
    except ValueError:
        flash("La cantidad debe ser un número entero positivo.", "error")
        return redirect(url_for('tienda'))
    
    conn = get_db_connection()
    cursor = conn.cursor(pymysql.cursors.DictCursor)
    cursor.execute("SELECT id, nombre, precio, cantidad FROM productos WHERE id = %s", (id,))
    producto = cursor.fetchone()
    conn.close()

    if not producto:
        flash("Producto no encontrado.", "error")
        return redirect(url_for('tienda'))

    id_str = str(id)
    cantidad_actual_carrito = int(session['carrito'][id_str]['cantidad']) if id_str in session['carrito'] else 0

    if (cantidad_actual_carrito + cantidad) > producto['cantidad']:
        flash(f"Solo quedan {producto['cantidad']} unidades de {producto['nombre']}. Tienes {cantidad_actual_carrito} en el carrito.", "error")
        return redirect(url_for('tienda'))

    if id_str in session['carrito']:
        session['carrito'][id_str]['cantidad'] = int(session['carrito'][id_str]['cantidad']) + cantidad 
    else:
        session['carrito'][id_str] = {
            'nombre': producto['nombre'],
            'precio': producto['precio'],
            'cantidad': cantidad 
        }
    
    session.modified = True 
    flash(f"{cantidad} x {producto['nombre']} añadido al carrito.", "success")
    return redirect(url_for('tienda'))

@app.route('/eliminar_carrito/<int:id>')
def eliminar_carrito(id):
    init_cart()
    id_str = str(id)
    
    if id_str in session['carrito']:
        nombre_producto = session['carrito'][id_str]['nombre']
        session['carrito'].pop(id_str)
        session.modified = True
        flash(f"'{nombre_producto}' eliminado del carrito.", "success")
    else:
        flash("El producto no estaba en el carrito.", "error")
    
    return redirect(url_for('ver_carrito'))


@app.route('/comprar', methods=['POST'])
def comprar():
    init_cart()

    if not session.get('usuario_id'):
        flash("Debes iniciar sesión para finalizar la compra.", "error")
        return redirect(url_for('login'))
        
    if not session['carrito']:
        flash("El carrito está vacío.", "error")
        return redirect(url_for('ver_carrito'))

    usuario_id = session['usuario_id']
    total_venta = get_cart_total()
    
    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        # 1. Crear la Venta
        cursor.execute("INSERT INTO ventas (usuario_id, total) VALUES (%s, %s)", (usuario_id, str(total_venta)))
        venta_id = cursor.lastrowid
        
        # 2. Iterar sobre el carrito y actualizar stock
        for id_str, item in session['carrito'].items():
            producto_id = int(id_str)
            cantidad = int(item['cantidad'])
            precio = float(item['precio'])
            
            # Insertar en venta_detalle
            cursor.execute("INSERT INTO venta_detalle (venta_id, producto_id, cantidad, precio_unitario) VALUES (%s, %s, %s, %s)",
                           (venta_id, producto_id, cantidad, str(precio)))
            
            # Restar del stock
            cursor.execute("UPDATE productos SET cantidad = cantidad - %s WHERE id = %s", (cantidad, producto_id))

        conn.commit()
        
        # 3. Vaciar carrito
        session['carrito'] = {}
        session.modified = True
        
        flash(f"¡Compra finalizada con éxito! Total: ${total_venta}", "success")
        return redirect(url_for('tienda'))

    except Exception as e:
        conn.rollback()
        print(f"ERROR AL PROCESAR LA COMPRA: {str(e)}") 
        flash(f"Error al procesar la compra. Verifique el stock o la conexión: {str(e)}", "error")
        return redirect(url_for('ver_carrito'))

    finally:
        conn.close()

# --- Rutas de Gestión de Productos ---

@app.route('/productos')
def productos():
    if 'usuario' not in session or session['rol'] != 'administrador':
        flash("Acceso denegado. Solo administradores.", "error")
        return redirect(url_for('login'))

    conn = get_db_connection()
    cursor = conn.cursor()
    # AÑADIR FILTRO: WHERE activo=1 (Para la gestión diaria)
    cursor.execute("SELECT id, nombre, cantidad, precio FROM productos WHERE activo = 1 ORDER BY nombre")
    productos = cursor.fetchall()
    conn.close()
    return render_template('productos.html', productos=productos)

@app.route('/producto_form', methods=['GET', 'POST'])
@app.route('/producto_form/<int:id>', methods=['GET', 'POST'])
def producto_form(id=None):
    if 'usuario' not in session or session['rol'] not in ['administrador', 'empleado']:
        flash("Acceso denegado. Solo personal autorizado.", "error")
        return redirect(url_for('login'))
        
    conn = get_db_connection()
    cursor = conn.cursor(pymysql.cursors.DictCursor)
    producto = None
    
    if id:
        cursor.execute("SELECT id, nombre, cantidad, precio, imagen_url FROM productos WHERE id = %s", (id,))
        producto = cursor.fetchone()
        if not producto:
            flash("Producto no encontrado.", "error")
            conn.close()
            return redirect(url_for('productos'))

    if request.method == 'POST':
        nombre = request.form['nombre']
        cantidad = int(request.form['cantidad'])
        precio = float(request.form['precio'])
        imagen_url = request.form.get('imagen_url', '') 

        try:
            if id:
                sql = "UPDATE productos SET nombre = %s, cantidad = %s, precio = %s, imagen_url = %s WHERE id = %s"
                cursor.execute(sql, (nombre, cantidad, precio, imagen_url, id))
                flash("Producto actualizado correctamente.", "success")
            else:
                sql = "INSERT INTO productos (nombre, cantidad, precio, imagen_url) VALUES (%s, %s, %s, %s)"
                cursor.execute(sql, (nombre, cantidad, precio, imagen_url))
                flash("Producto guardado correctamente.", "success")
            
            conn.commit()
            return redirect(url_for('productos'))
        except Exception as e:
            flash(f"Error al guardar el producto: {str(e)}", "error")
            
    conn.close()
    return render_template('producto_form.html', id=id, producto=producto)


@app.route('/producto/borrar/<int:id>')
def borrar_producto(id):
    if 'usuario' not in session or session['rol'] != 'administrador':
        flash("Acceso denegado. Solo administradores.", "error")
        return redirect(url_for('login'))

    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # CAMBIO CLAVE: Usamos UPDATE para marcar como inactivo (Soft Delete)
        # Esto asume que tienes la columna 'activo' en tu tabla 'productos'.
        cursor.execute("UPDATE productos SET activo = 0 WHERE id=%s", (id,))
        
        conn.commit()
        conn.close()
        flash("Producto desactivado correctamente. Se mantendrá su historial de ventas.", "success")
    except Exception as e:
        flash(f"Error al desactivar: {str(e)}", "error")

    return redirect(url_for('productos'))


# --- RUTAS DE GESTIÓN DE USUARIOS (NUEVAS) ---

@app.route('/usuarios')
def gestionar_usuarios():
    if 'usuario' not in session or session['rol'] != 'administrador':
        flash("Acceso denegado. Solo administradores pueden gestionar usuarios.", "error")
        return redirect(url_for('login'))
    
    conn = get_db_connection()
    cursor = conn.cursor(pymysql.cursors.DictCursor)
    # Seleccionamos todos los campos excepto el password por seguridad
    cursor.execute("SELECT idusuario, usuario, rol FROM usuarios ORDER BY idusuario DESC")
    usuarios = cursor.fetchall()
    conn.close()
    return render_template('usuarios.html', usuarios=usuarios)

@app.route('/usuario_form', methods=['GET', 'POST'])
@app.route('/usuario_form/<int:id>', methods=['GET', 'POST'])
def usuario_form(id=None):
    if 'usuario' not in session or session['rol'] != 'administrador':
        flash("Acceso denegado. Solo administradores.", "error")
        return redirect(url_for('login'))
        
    conn = get_db_connection()
    cursor = conn.cursor(pymysql.cursors.DictCursor)
    user_data = None
    
    if id:
        # Modo Edición: Cargar datos del usuario
        cursor.execute("SELECT idusuario, usuario, rol FROM usuarios WHERE idusuario = %s", (id,))
        user_data = cursor.fetchone()
        if not user_data:
            flash("Usuario no encontrado.", "error")
            conn.close()
            return redirect(url_for('gestionar_usuarios'))

    if request.method == 'POST':
        # Capturar datos del formulario
        nuevo_usuario = request.form['usuario']
        nueva_contraseña = request.form.get('password') 
        nuevo_rol = request.form['rol']
        
        # Validación
        if not nuevo_usuario or not nuevo_rol:
            flash("El usuario y el rol son obligatorios.", "error")
            conn.close()
            return render_template('usuario_form.html', id=id, user_data=user_data)
        
        # Encriptar contraseña solo si se proporciona una nueva
        contraseña_encriptada = None
        if nueva_contraseña:
            contraseña_encriptada = generate_password_hash(nueva_contraseña)

        try:
            if id:
                # Actualizar Usuario
                if contraseña_encriptada:
                    sql = "UPDATE usuarios SET usuario = %s, rol = %s, password = %s WHERE idusuario = %s"
                    cursor.execute(sql, (nuevo_usuario, nuevo_rol, contraseña_encriptada, id))
                else:
                    sql = "UPDATE usuarios SET usuario = %s, rol = %s WHERE idusuario = %s"
                    cursor.execute(sql, (nuevo_usuario, nuevo_rol, id))
                flash(f"Usuario '{nuevo_usuario}' actualizado correctamente.", "success")
            else:
                # Crear Nuevo Usuario: Contraseña es obligatoria aquí
                if not nueva_contraseña:
                    flash("La contraseña es obligatoria para crear un nuevo usuario.", "error")
                    conn.close()
                    return render_template('usuario_form.html', id=id, user_data=user_data)

                # Inserción
                sql = "INSERT INTO usuarios (usuario, password, rol) VALUES (%s, %s, %s)"
                cursor.execute(sql, (nuevo_usuario, contraseña_encriptada, nuevo_rol))
                flash(f"Usuario '{nuevo_usuario}' creado correctamente.", "success")
            
            conn.commit()
            return redirect(url_for('gestionar_usuarios'))
        except pymysql.err.IntegrityError:
            flash("Error: El nombre de usuario ya existe.", "error")
            # Volvemos a renderizar con los datos ingresados
            user_data = {'usuario': nuevo_usuario, 'rol': nuevo_rol, 'idusuario': id}
            conn.close()
            return render_template('usuario_form.html', id=id, user_data=user_data)
        except Exception as e:
            flash(f"Error al guardar el usuario: {str(e)}", "error")
            conn.close()
            return render_template('usuario_form.html', id=id, user_data=user_data)
            
    conn.close()
    return render_template('usuario_form.html', id=id, user_data=user_data)

@app.route('/borrar_usuario/<int:id>')
def borrar_usuario(id):
    if 'usuario' not in session or session['rol'] != 'administrador':
        flash("Acceso denegado. Solo administradores pueden gestionar usuarios.", "error")
        return redirect(url_for('gestionar_usuarios'))

    # Evitar que un administrador se borre a sí mismo
    if int(id) == session.get('usuario_id'):
        flash("No puedes desactivar tu propia cuenta mientras está activa.", "error")
        return redirect(url_for('gestionar_usuarios'))

    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # 1. CONTAR VENTAS ASOCIADAS
        cursor.execute("SELECT COUNT(*) FROM ventas WHERE usuario_id = %s", (id,))
        ventas_count = cursor.fetchone()[0]
        
        if ventas_count > 0:
            # Opción 1: TIENE VENTAS ASOCIADAS (Solo Inactivar)
            
            # Nota: Esto asume que tienes la columna 'activo' en tu tabla usuarios.
            # Si no la tienes, DEBES crearla: ALTER TABLE usuarios ADD COLUMN activo TINYINT(1) DEFAULT 1;
            cursor.execute("UPDATE usuarios SET activo = 0 WHERE idusuario = %s", (id,))
            conn.commit()
            flash("El usuario tiene ventas asociadas. Solo se ha **inactivado** su cuenta.", "warning")
            
        else:
            # Opción 2: NO TIENE VENTAS ASOCIADAS (Borrado Físico)
            
            # Borrar el usuario de forma permanente
            cursor.execute("DELETE FROM usuarios WHERE idusuario = %s", (id,))
            conn.commit()
            flash("Usuario eliminado permanentemente (no tenía ventas asociadas).", "success")
            
        conn.close()
        
    except Exception as e:
        flash(f"Error al procesar la solicitud: {str(e)}", "error")
        
    return redirect(url_for('gestionar_usuarios'))


if __name__ == '__main__':
    app.run(debug=True, port=5000)